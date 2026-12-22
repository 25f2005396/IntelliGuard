"""Puts together what is known about an incident. Uses only records, and every sentence names them.

Facts are what was recorded. Interpretations are what rules concluded, and are marked as such.
"""

import math
import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, tuple_
from sqlalchemy.orm import Session

from app.core.permissions import Perm
from app.database.base import utcnow
from app.models import (
    Alert,
    Camera,
    CameraHealth,
    DetectionEvent,
    Incident,
    IncidentRelationship,
    TrackAssociation,
    TrackedObject,
)
from app.rules.explain import TITLES
from app.schemas.search import (
    AnalysisOut,
    CameraFactsOut,
    EvidenceRefOut,
    RelatedOut,
    SourceOut,
    StatementOut,
    TimelineOut,
)
from app.services import incident_service, settings_service
from app.services.context import Actor

RELATED_WITHIN = timedelta(hours=24)
MAX_RELATED = 10
UNSURE = 0.5
END_TEXTS = {
    "left": "left",
    "lost": "was no longer visible",
    "over": "stopped",
    "camera_stopped": "could not be followed further, because the camera stopped",
    "rule_changed": "was no longer checked, because the rule was changed",
    "back_online": "came back",
    "unknown": "could not be followed further, because the server stopped",
}


class _Writer:
    """Formats times and names sources."""

    def __init__(self, zone: ZoneInfo) -> None:
        self._zone = zone

    def at(self, moment: datetime) -> str:
        return f"{moment.astimezone(self._zone):%d %b %Y %H:%M:%S}"

    def event(self, event: DetectionEvent) -> SourceOut:
        label = f"{TITLES[event.type]}, {event.camera_name}, {self.at(event.occurred_at)}"
        return SourceOut(kind="event", id=str(event.id), label=label, at=event.occurred_at)

    @staticmethod
    def incident(incident: Incident) -> SourceOut:
        label = f"Incident {incident.number}"
        return SourceOut(
            kind="incident", id=str(incident.id), label=label, at=incident.first_event_at
        )


def analyse(db: Session, actor: Actor, incident_id: uuid.UUID) -> AnalysisOut:
    incident = incident_service.get_incident(db, incident_id)
    events = incident_service.events_of(db, incident_id)
    write = _Writer(ZoneInfo(settings_service.get_all(db).timezone))
    may_see = Perm.EVIDENCE_VIEW in actor.permissions
    movements = _movements(db, events) if may_see else []
    limitations = [
        "Written by fixed rules from stored records. It adds no assumptions about intentions.",
        "What no camera saw or no rule reported is missing here.",
    ]
    if len(events) == incident_service.MAX_EVENTS:
        limitations.append(f"Only the newest {len(events)} events were considered.")
    if not may_see:
        limitations.append("Your role cannot view evidence and movements, so they are left out.")
    return AnalysisOut(
        incident_id=incident.id,
        number=incident.number,
        title=incident.title,
        generated_at=utcnow(),
        summary=_summary(incident, events, write),
        timeline=_timeline(db, incident, events, write),
        cameras=_cameras(db, incident, events, write),
        observations=_observations(db, events, movements, write),
        rules=_rules(events, write),
        confidence=_confidence(events, write),
        interpretations=_interpretations(db, incident, events, write),
        related=_related(db, incident, movements),
        evidence=[
            EvidenceRefOut(
                evidence_id=item.id,
                event_id=event.id,
                kind=item.kind,  # type: ignore[arg-type]
                starts_at=item.starts_at,
                ends_at=item.ends_at,
                sha256=item.sha256,
            )
            for event in events
            for item in event.evidence
        ]
        if may_see
        else None,
        review_steps=_review_steps(incident, events, movements, may_see, write),
        limitations=limitations,
    )


def _count(number: int, one: str) -> str:
    return f"{number} {one}{'' if number == 1 else 's'}"


def _span(seconds: float) -> str:
    seconds = round(seconds)
    if seconds < 120:
        return _count(seconds, "second")
    return _count(seconds // 60, "minute") + (f" {seconds % 60} s" if seconds % 60 else "")


def _summary(
    incident: Incident, events: list[DetectionEvent], write: _Writer
) -> list[StatementOut]:
    own = write.incident(incident)
    out = []
    if incident.opened_by:
        text = f"{incident.opened_by} opened this incident by hand."
        if incident.description:
            text += f" Their description: {incident.description}"
        out.append(StatementOut(text=text, sources=[own]))
    if events:
        cameras = sorted({e.camera_name for e in events})
        where = f"at {', '.join(cameras[:-1])} and {cameras[-1]}" if cameras[1:] else cameras[0]
        where = where if cameras[1:] else f"at {where}"
        if len(events) == 1:
            text = f"One event was recorded {where} on {write.at(events[0].occurred_at)}."
        else:
            length = (events[-1].occurred_at - events[0].occurred_at).total_seconds()
            text = (
                f"{len(events)} events were recorded {where} within {_span(length)}, "
                f"from {write.at(events[0].occurred_at)} to {write.at(events[-1].occurred_at)}."
            )
        ends = [write.event(events[0])] + ([write.event(events[-1])] if events[1:] else [])
        out.append(StatementOut(text=text, sources=ends))
        kinds = Counter(TITLES[e.type].lower() for e in events)
        if events[1:]:
            text = ", ".join(f"{name} ({n})" for name, n in kinds.most_common())
            firsts = {e.type: e for e in reversed(events)}
            sources = [write.event(e) for e in firsts.values()]
            out.append(StatementOut(text=f"By type: {text}.", sources=sources))
        out.append(
            StatementOut(text=f"First: {events[0].summary}", sources=[write.event(events[0])])
        )
        if events[1:]:
            last = events[-1]
            out.append(StatementOut(text=f"Last: {last.summary}", sources=[write.event(last)]))
    status = incident_service.STATUS_NAMES[incident.status].lower()
    text = f"The status is {status}."
    if incident.confirmed_at:
        who = incident.confirmed_by.full_name if incident.confirmed_by else "a removed user"
        text += f" {who} confirmed it as a security incident on {write.at(incident.confirmed_at)}."
    else:
        text += " No person has confirmed it as a security incident."
    out.append(StatementOut(text=text, sources=[own]))
    return out


def _timeline(
    db: Session, incident: Incident, events: list[DetectionEvent], write: _Writer
) -> list[TimelineOut]:
    out = []
    for event in events:
        source = write.event(event)
        out.append(
            TimelineOut(at=event.occurred_at, kind="event", text=event.summary, source=source)
        )
        if event.ended_at and event.end_reason:
            who = (
                event.camera_name
                if event.track_number is None
                else f"{(event.class_name or '').capitalize()} {event.track_number}"
            )
            text = f"{who} {END_TEXTS.get(event.end_reason, 'was no longer followed')}."
            text += (
                f" That was {_span((event.ended_at - event.occurred_at).total_seconds())} later."
            )
            out.append(TimelineOut(at=event.ended_at, kind="end", text=text, source=source))
    for alert in db.scalars(select(Alert).where(Alert.incident_id == incident.id)):
        text = f"People were alerted: {alert.severity}."
        source = SourceOut(
            kind="event", id=str(alert.event_id), label="Event that caused it", at=alert.created_at
        )
        out.append(TimelineOut(at=alert.created_at, kind="alert", text=text, source=source))
    for action in incident_service.activity_of(db, incident.id):
        label = f"Entry by {action.author_label}"
        source = SourceOut(kind="action", id=str(action.id), label=label, at=action.created_at)
        text = f"{action.author_label}: {action.text}"
        out.append(TimelineOut(at=action.created_at, kind="person", text=text, source=source))
    return sorted(out, key=lambda t: t.at)


def _cameras(
    db: Session, incident: Incident, events: list[DetectionEvent], write: _Writer
) -> list[CameraFactsOut]:
    counts = Counter((e.camera_id, e.camera_name) for e in events)
    if not counts and incident.camera_id:
        counts[incident.camera_id, incident.camera_name] = 0
    out = []
    for (camera_id, name), number in counts.most_common():
        camera = db.get(Camera, camera_id) if camera_id else None
        changes = db.scalars(
            select(CameraHealth)
            .where(
                CameraHealth.camera_id == camera_id,
                CameraHealth.is_transition,
                CameraHealth.status.in_(("reconnecting", "stopped")),
                CameraHealth.observed_at >= incident.first_event_at - timedelta(minutes=5),
                CameraHealth.observed_at <= incident.last_event_at + timedelta(minutes=5),
            )
            .order_by(CameraHealth.observed_at)
            .limit(20)
        )
        interruptions = [
            StatementOut(
                text=f"{name} {'lost its connection' if c.status == 'reconnecting' else 'stopped'} "
                f"on {write.at(c.observed_at)}. Nothing was seen until it was back.",
                sources=[
                    SourceOut(
                        kind="camera",
                        id=str(camera_id),
                        label="Connection history",
                        at=c.observed_at,
                    )
                ],
            )
            for c in changes
        ]
        out.append(
            CameraFactsOut(
                camera_id=camera_id,
                name=name,
                source_type=camera.source_type if camera else None,
                events=number,
                interruptions=interruptions,
            )
        )
    return out


def _observations(
    db: Session,
    events: list[DetectionEvent],
    movements: Sequence[TrackAssociation],
    write: _Writer,
) -> list[StatementOut]:
    """What is known about each tracked object, from the moment it appeared."""
    by_track: dict[tuple[uuid.UUID, int], list[DetectionEvent]] = defaultdict(list)
    for event in events:
        if event.session_id and event.track_number is not None:
            by_track[event.session_id, event.track_number].append(event)
    tracks = {
        (t.session_id, t.track_number): t
        for t in db.scalars(
            select(TrackedObject).where(
                tuple_(TrackedObject.session_id, TrackedObject.track_number).in_(list(by_track))
            )
        )
    }
    out = []
    for key, own in by_track.items():
        first = own[0]
        who = f"{(first.class_name or '').capitalize()} {first.track_number} at {first.camera_name}"
        sources = [write.event(e) for e in own[:3]]
        track = tracks.get(key)
        if track is None:
            text = (
                f"{who} caused {_count(len(own), 'event')}. The track itself is no longer stored."
            )
            out.append(StatementOut(text=text, sources=sources))
            continue
        length = (track.last_seen_at - track.first_seen_at).total_seconds()
        text = (
            f"{who} was visible for {_span(length)}, from {write.at(track.first_seen_at)}, and "
            f"caused {_count(len(own), 'event')}."
        )
        steps = [p[1:] for p in track.path]
        way = sum(math.dist(a, b) for a, b in pairwise(steps))
        text += f" It covered {way:.1f} times the width of the picture."
        if track.anomaly_score is not None and track.anomaly_score >= 0:
            text += f" Its movement was rarer than {track.anomaly_score:.0f}% of the baseline."
        source = SourceOut(
            kind="track",
            id=str(track.id),
            label=f"Track {track.track_number}",
            at=track.first_seen_at,
        )
        out.append(StatementOut(text=text, sources=[source, *sources]))
    names = {c.id: c.name for c in db.scalars(select(Camera))} if movements else {}
    for m in movements:
        text = (
            f"Person {m.from_number} at {names.get(m.from_camera_id, 'a removed camera')} and "
            f"person {m.to_number} at {names.get(m.to_camera_id, 'a removed camera')} may be the "
            f"same one: similar clothing colours, and the time fits (score {m.score:.2f}). "
        )
        text += {
            "confirmed": f"{m.reviewed_by} confirmed this.",
            "possible": "Nobody has reviewed this. It is no proof.",
        }[m.status]
        source = SourceOut(
            kind="movement", id=str(m.id), label="Suggested movement", at=m.appeared_at
        )
        out.append(StatementOut(text=text, basis="interpretation", sources=[source]))
    return out


def _movements(db: Session, events: list[DetectionEvent]) -> Sequence[TrackAssociation]:
    keys = {(e.session_id, e.track_number) for e in events if e.session_id and e.track_number}
    if not keys:
        return []
    a, b = TrackAssociation, list(keys)
    return db.scalars(
        select(a)
        .where(
            a.status != "rejected",
            or_(
                tuple_(a.from_session_id, a.from_number).in_(b),
                tuple_(a.to_session_id, a.to_number).in_(b),
            ),
        )
        .order_by(a.score.desc())
        .limit(20)
    ).all()


def _rules(events: list[DetectionEvent], write: _Writer) -> list[StatementOut]:
    groups: dict[tuple[str, str], list[DetectionEvent]] = defaultdict(list)
    for event in events:
        groups[event.type, event.rule_name].append(event)
    out = []
    for (kind, name), own in groups.items():
        details = own[0].details
        text = f"“{name}” reported {TITLES[kind].lower()} {_count(len(own), 'time')}"
        text += f", with severity {own[0].severity}."
        if details.get("dwell_limit"):
            text += f" Its limit was {_span(details['dwell_limit'])}."
        schedule = details.get("schedule")
        text += f" It applied because “{schedule}” was active." if schedule else ""
        out.append(StatementOut(text=text, sources=[write.event(e) for e in own[:3]]))
    return out


def _confidence(events: list[DetectionEvent], write: _Writer) -> list[StatementOut]:
    seen = [e for e in events if e.confidence is not None]
    if not seen:
        return []
    low, high = (pick(seen, key=lambda e: e.confidence or 0) for pick in (min, max))
    models = ", ".join(sorted({e.model for e in seen if e.model}))
    text = f"The model {models} was {low.confidence:.0%}"
    text += f" to {high.confidence:.0%}" if high.confidence != low.confidence else ""
    text += " confident about the type of object. This says nothing about how serious it was."
    out = [StatementOut(text=text, sources=[write.event(low), write.event(high)][: len(seen)])]
    unsure = [e for e in seen if (e.confidence or 0) < UNSURE]
    if unsure:
        verb = "is" if len(unsure) == 1 else "are"
        text = f"{_count(len(unsure), 'event')} {verb} based on less than {UNSURE:.0%} confidence."
        out.append(StatementOut(text=text, sources=[write.event(e) for e in unsure[:5]]))
    return out


def _interpretations(
    db: Session, incident: Incident, events: list[DetectionEvent], write: _Writer
) -> list[StatementOut]:
    own = write.incident(incident)
    out = [
        StatementOut(
            text=f"Priority {incident.priority}: {incident.priority_reason}",
            basis="interpretation",
            sources=[own],
        )
    ]
    known = {e.id: e for e in events}
    combined: dict[str, list[DetectionEvent]] = {}
    grouped: Counter[str] = Counter()
    for r in db.scalars(
        select(IncidentRelationship)
        .where(IncidentRelationship.incident_id == incident.id)
        .order_by(IncidentRelationship.created_at)
    ):
        if r.kind != "combination":
            grouped[r.kind] += 1
            continue
        chain = combined.setdefault(r.reason, [])
        chain += [
            known[i]
            for i in (r.source_event_id, r.target_event_id)
            if i in known and known[i] not in chain
        ]
    for reason, chain in combined.items():
        if chain:
            text = f"These events fit the correlation rule {reason}."
            sources = [write.event(e) for e in chain]
            out.append(StatementOut(text=text, basis="interpretation", sources=sources))
    names = {
        "same_object": "the same tracked object",
        "same_camera": "the same camera shortly after",
    }
    names["repeat"] = "a repetition"
    if grouped and events:
        text = ", ".join(f"{names[k]} ({n})" for k, n in grouped.most_common())
        text = (
            f"Events were put together because of {text}. This alone does not prove a connection."
        )
        sources = [write.event(e) for e in events[:5]]
        out.append(StatementOut(text=text, basis="interpretation", sources=sources))
    notes: dict[str, list[DetectionEvent]] = defaultdict(list)
    for event in events:
        for note in event.details.get("limitations", []):
            notes[note].append(event)
    for note, about in notes.items():
        sources = [write.event(e) for e in about[:3]]
        out.append(StatementOut(text=note, basis="interpretation", sources=sources))
    return out


def _related(
    db: Session, incident: Incident, movements: Sequence[TrackAssociation]
) -> list[RelatedOut]:
    reasons: dict[uuid.UUID, str] = {}
    for m in movements:
        for session, number in (
            (m.from_session_id, m.from_number),
            (m.to_session_id, m.to_number),
        ):
            for found in db.scalars(
                select(DetectionEvent.incident_id).where(
                    DetectionEvent.session_id == session,
                    DetectionEvent.track_number == number,
                    DetectionEvent.incident_id.is_not(None),
                )
            ):
                if found:
                    reasons.setdefault(found, "Someone who looked alike, see the observations")
    if incident.camera_id:
        nearby = select(Incident.id).where(
            Incident.camera_id == incident.camera_id,
            Incident.last_event_at >= incident.first_event_at - RELATED_WITHIN,
            Incident.first_event_at <= incident.last_event_at + RELATED_WITHIN,
        )
        for found in db.scalars(nearby.order_by(Incident.last_event_at.desc()).limit(50)):
            reasons.setdefault(found, "Same camera within a day")
    reasons.pop(incident.id, None)
    rows = db.scalars(
        select(Incident)
        .where(Incident.id.in_(list(reasons)))
        .order_by(Incident.last_event_at.desc())
        .limit(MAX_RELATED)
    )
    return [
        RelatedOut(
            incident_id=i.id,
            number=i.number,
            title=i.title,
            status=i.status,  # type: ignore[arg-type]
            priority=i.priority,  # type: ignore[arg-type]
            last_event_at=i.last_event_at,
            reason=reasons[i.id],
        )
        for i in rows
    ]


def _review_steps(
    incident: Incident,
    events: list[DetectionEvent],
    movements: Sequence[TrackAssociation],
    may_see: bool,
    write: _Writer,
) -> list[StatementOut]:
    """What a person should still look at. Follows only from what is missing or open."""
    own, out = write.incident(incident), []

    def step(text: str, about: Sequence[DetectionEvent] = ()) -> None:
        sources = [write.event(e) for e in about[:5]] or [own]
        out.append(StatementOut(text=text, basis="interpretation", sources=sources))

    is_open = incident.status not in incident_service.CLOSED
    if is_open and incident.status == "new":
        step("Acknowledge the incident, so others know that someone looks at it.")
    unjudged = [e for e in events if e.feedback is None or e.feedback.verdict == "needs_review"]
    with_clip = [e for e in unjudged if any(i.kind == "clip" for i in e.evidence)]
    if may_see and with_clip:
        worst = sorted(with_clip, key=lambda e: -incident_service.SEVERITIES.index(e.severity))
        step(
            "Watch the clips, the most serious events first, and say whether each is right.", worst
        )
    unsure = [e for e in unjudged if e.confidence is not None and e.confidence < UNSURE]
    if unsure:
        step("Check what the object really was. The detector was not sure.", unsure)
    missing = [e for e in events if e.evidence_status in ("failed", "partial", "expired")]
    if missing:
        step("Look for other recordings of these moments. Evidence is missing here.", missing)
    offline = [e for e in events if e.type == "camera_offline"]
    if offline:
        step("Check the camera, its power and its network on site.", offline)
    for m in movements:
        if m.status == "possible":
            source = SourceOut(
                kind="movement", id=str(m.id), label="Suggested movement", at=m.appeared_at
            )
            text = "Compare the pictures of the suggested movement, then confirm or reject it."
            out.append(StatementOut(text=text, basis="interpretation", sources=[source]))
            break
    if is_open and incident.assignee_id is None:
        step("Assign the incident to someone.")
    if is_open and incident.confirmed_at is None:
        step("Decide whether this was a security incident: confirm it, or mark a false positive.")
    if incident.confirmed_at and not incident.keep_evidence and events:
        step("Exempt the evidence from automatic removal if it is still needed.")
    return out
