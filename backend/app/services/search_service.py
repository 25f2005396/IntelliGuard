"""Runs validated filters. Text never reaches the database as anything else than a value."""

import uuid
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.database.base import utcnow
from app.models import (
    ActivityRule,
    Boundary,
    Camera,
    DetectionEvent,
    Evidence,
    Incident,
    IncidentActivity,
    Zone,
)
from app.rules import language
from app.rules.explain import TITLES
from app.schemas.search import CameraHitOut, SearchFilters, SearchIn, SearchOut, UnderstoodOut
from app.services import incident_service, settings_service
from app.services.context import Actor

# The newest ones, when so many match that looking through all would take too long.
MAX_CANDIDATES = 50_000
MAX_RANKED = 2000
# Below this, a description has next to nothing in common with the words.
MIN_SIMILARITY = 0.12
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
EVIDENCE = {
    "any": "with evidence",
    "clip": "with a video clip",
    "snapshot": "with a snapshot",
    "missing": "without evidence",
}


def search(db: Session, actor: Actor, data: SearchIn) -> SearchOut:
    zone = ZoneInfo(settings_service.get_all(db).timezone)
    problems: list[str] = []
    filters = data.filters
    if filters is None:
        parsed = language.parse(data.text, utcnow().astimezone(zone), _vocabulary(db))
        filters, problems = SearchFilters(**parsed.filters), parsed.problems
    out = SearchOut(
        filters=filters,
        understood=describe(db, filters, zone),
        problems=problems,
        total=0,
        page=data.page,
        page_size=data.page_size,
    )
    if problems:
        return out  # Results that ignore part of the question would mislead.
    first = (data.page - 1) * data.page_size
    part = slice(first, first + data.page_size)
    if filters.target == "incidents":
        found = _incidents(db, filters, zone)
        out.total = len(found)
        rows = {
            i.id: i for i in db.scalars(select(Incident).where(Incident.id.in_(found[part]))).all()
        }
        # In between, some may have been removed.
        ordered = [rows[i] for i in found[part] if i in rows]
        out.incidents = incident_service.with_counts(db, ordered)
        return out
    events = _events(db, filters, zone)
    out.is_limited = len(events) == MAX_CANDIDATES
    if filters.target == "cameras":
        cameras: dict[tuple[uuid.UUID | None, str], CameraHitOut] = {}
        for _, at, camera_id, name, _ in events:  # Newest first.
            hit = cameras.setdefault(
                (camera_id, name),
                CameraHitOut(camera_id=camera_id, camera_name=name, events=0, last_event_at=at),
            )
            hit.events += 1
        hits = sorted(cameras.values(), key=lambda h: (-h.events, h.camera_name))
        out.total, out.cameras = len(hits), hits[part]
        return out
    out.total = len(events)
    ids = [e[0] for e in events[part]]
    by_id = {
        e.id: e for e in db.scalars(select(DetectionEvent).where(DetectionEvent.id.in_(ids))).all()
    }
    out.events = [incident_service.event_out(by_id[i], actor) for i in ids if i in by_id]
    return out


def _vocabulary(db: Session) -> language.Vocabulary:
    cameras = {c.name: c.id for c in db.scalars(select(Camera))}
    names = {n for (n,) in db.execute(select(DetectionEvent.rule_name).distinct())}
    for model in (Zone, Boundary, ActivityRule):
        names |= set(db.scalars(select(model.name)))
    return language.Vocabulary(cameras, sorted(names - set(cameras)))


def _events(db: Session, filters: SearchFilters, zone: ZoneInfo) -> list[Any]:
    """(id, time, camera, camera name, incident) of all matching events, newest first."""
    query: Select[Any] = select(
        DetectionEvent.id,
        DetectionEvent.occurred_at,
        DetectionEvent.camera_id,
        DetectionEvent.camera_name,
        DetectionEvent.incident_id,
    )
    if filters.since:
        query = query.where(DetectionEvent.occurred_at >= filters.since)
    if filters.until:
        query = query.where(DetectionEvent.occurred_at < filters.until)
    for column, values in (
        (DetectionEvent.camera_id, filters.camera_ids),
        (DetectionEvent.rule_name, filters.rule_names),
        (DetectionEvent.type, filters.event_types),
        (DetectionEvent.class_name, filters.objects),
    ):
        if values:
            query = query.where(column.in_(values))
    if filters.track_number:
        query = query.where(DetectionEvent.track_number == filters.track_number)
    if filters.evidence:
        kinds = select(Evidence.id).where(Evidence.event_id == DetectionEvent.id)
        if filters.evidence in ("clip", "snapshot"):
            kinds = kinds.where(Evidence.kind == filters.evidence)
        exists = kinds.exists()
        query = query.where(~exists if filters.evidence == "missing" else exists)
    if filters.target != "incidents":
        if filters.severities:
            query = query.where(DetectionEvent.severity.in_(filters.severities))
        for word in filters.words:
            query = query.where(
                DetectionEvent.summary.icontains(word, autoescape=True)
                | DetectionEvent.camera_name.icontains(word, autoescape=True)
            )
        if filters.statuses:
            query = query.join(Incident, Incident.id == DetectionEvent.incident_id).where(
                Incident.status.in_(filters.statuses)
            )
    query = query.order_by(DetectionEvent.occurred_at.desc(), DetectionEvent.id)
    rows = db.execute(query.limit(MAX_CANDIDATES)).all()
    if filters.hours is None and not filters.weekdays:
        return list(rows)
    return [r for r in rows if _at_that_time(r[1].astimezone(zone), filters)]


def _at_that_time(local: datetime, filters: SearchFilters) -> bool:
    """Times of day depend on the timezone, which databases handle differently."""
    if filters.weekdays and local.weekday() not in filters.weekdays:
        return False
    if filters.hours is None:
        return True
    start, end = (time.fromisoformat(t) for t in filters.hours)
    now = local.time().replace(tzinfo=None)
    return start <= now < end if start < end else now >= start or now < end


def _incidents(db: Session, filters: SearchFilters, zone: ZoneInfo) -> list[uuid.UUID]:
    query = select(Incident.id, Incident.first_event_at, Incident.camera_id)
    if filters.severities:
        query = query.where(Incident.priority.in_(filters.severities))
    if filters.statuses:
        query = query.where(Incident.status.in_(filters.statuses))
    query = query.order_by(Incident.last_event_at.desc(), Incident.id).limit(MAX_CANDIDATES)
    about_events = SearchFilters(
        target="incidents",
        **filters.model_dump(exclude={"target", "severities", "statuses", "words"}),
    )
    rows = db.execute(query).all()
    if about_events != SearchFilters(target="incidents"):
        matching = {e[4] for e in _events(db, about_events, zone)}
        # Incidents opened by hand have no events, but they have a time and maybe a camera.
        only_place_and_time = not about_events.model_dump(
            exclude={"target", "camera_ids", "since", "until", "hours", "weekdays"},
            exclude_defaults=True,
        )
        rows = [
            r
            for r in rows
            if r[0] in matching or (only_place_and_time and _fits(r[1], r[2], filters, zone))
        ]
    found = [r[0] for r in rows]
    return _ranked(db, found[:MAX_RANKED], filters.words) if filters.words else found


def _fits(
    at: datetime, camera_id: uuid.UUID | None, filters: SearchFilters, zone: ZoneInfo
) -> bool:
    return (
        (not filters.camera_ids or camera_id in filters.camera_ids)
        and (filters.since is None or at >= filters.since)
        and (filters.until is None or at < filters.until)
        and _at_that_time(at.astimezone(zone), filters)
    )


def _ranked(db: Session, ids: list[uuid.UUID], words: list[str]) -> list[uuid.UUID]:
    """Best match first. Parts of words count, so "unload" also finds "unloading"."""
    texts: dict[uuid.UUID, list[str]] = {i: [] for i in ids}
    for column in (Incident.title, Incident.description, Incident.camera_name):
        for key, text in db.execute(select(Incident.id, column)):
            if key in texts:
                texts[key].append(text)
    for key, text in db.execute(
        select(DetectionEvent.incident_id, func.min(DetectionEvent.summary)).group_by(
            DetectionEvent.incident_id, DetectionEvent.rule_name, DetectionEvent.type
        )
    ):
        if key in texts:
            texts[key].append(text)
    notes = select(IncidentActivity.incident_id, IncidentActivity.text).where(
        IncidentActivity.kind == "note"
    )
    for key, text in db.execute(notes):
        if key in texts:
            texts[key].append(text)
    if not texts:
        return []
    # Imported here, because it takes a second and most searches do not need it.
    from sklearn.feature_extraction.text import TfidfVectorizer

    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
    documents = vectorizer.fit_transform([" ".join(t) for t in texts.values()])
    scores = (documents @ vectorizer.transform([" ".join(words)]).T).toarray().ravel()
    best = sorted(zip(scores, range(len(ids)), ids, strict=True), key=lambda s: (-s[0], s[1]))
    return [i for score, _, i in best if score >= MIN_SIMILARITY]


def describe(db: Session, filters: SearchFilters, zone: ZoneInfo) -> list[UnderstoodOut]:
    """Each filter in words, so people see what was actually searched for."""
    parts: list[tuple[str, str]] = []
    if filters.camera_ids:
        names = db.scalars(select(Camera.name).where(Camera.id.in_(filters.camera_ids)))
        parts.append(("camera_ids", f"at {_any(sorted(names)) or 'a removed camera'}"))
    if filters.rule_names:
        parts.append(("rule_names", f"rule {_any(filters.rule_names)}"))
    if filters.event_types:
        parts.append(("event_types", _any([TITLES[t].lower() for t in filters.event_types])))
    if filters.objects:
        parts.append(("objects", f"by a {_any(list(filters.objects))}"))
    if filters.track_number:
        parts.append(("track_number", f"number {filters.track_number}"))
    if filters.severities:
        what = "priority" if filters.target == "incidents" else "severity"
        parts.append(("severities", f"{what} {_any(list(filters.severities))}"))
    if filters.statuses:
        names = [incident_service.STATUS_NAMES[s].lower() for s in filters.statuses]
        parts.append(("statuses", f"status {_any(names)}"))
    if filters.evidence:
        parts.append(("evidence", EVIDENCE[filters.evidence]))
    if filters.since:
        parts.append(("since", f"from {filters.since.astimezone(zone):%d %b %Y %H:%M}"))
    if filters.until:
        parts.append(("until", f"until {filters.until.astimezone(zone):%d %b %Y %H:%M}"))
    if filters.hours:
        parts.append(("hours", f"daily from {filters.hours[0]} to {filters.hours[1]}"))
    if filters.weekdays:
        parts.append(("weekdays", f"on {_any([DAY_NAMES[d] for d in filters.weekdays])}"))
    if filters.words:
        parts.append(("words", f"mentions {' '.join(filters.words)}"))
    return [UnderstoodOut(field=key, text=text) for key, text in parts]


def _any(names: list[str]) -> str:
    return (
        names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}" if names else ""
    )
