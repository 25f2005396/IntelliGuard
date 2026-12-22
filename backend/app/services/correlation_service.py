"""Groups events into incidents, says why, and gives the incident its priority."""

import uuid
from datetime import timedelta
from itertools import pairwise

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.database.base import utcnow
from app.models import (
    Alert,
    CameraLink,
    CorrelationRule,
    DetectionEvent,
    Incident,
    IncidentRelationship,
    Zone,
)
from app.models.security import SEVERITIES
from app.rules import correlation, priority
from app.rules.correlation import Combination, Seen
from app.rules.explain import TITLES
from app.schemas.common import PageParams
from app.schemas.intelligence import CorrelationRuleIn
from app.schemas.system import SettingsOut
from app.services import audit_service
from app.services.context import Actor
from app.services.incident_service import CLOSED, next_number

MAX_CONSIDERED = 300
JOINS = {
    "same_object": "the same tracked object",
    "same_camera": "the same camera, {seconds} later",
    "repeat": "the same rule reported the same object again, {seconds} later",
}


def rank(severity: str) -> int:
    return SEVERITIES.index(severity)


def group(db: Session, event: DetectionEvent, settings: SettingsOut) -> Alert | None:
    """Join a related open incident or open a new one. Returns an alert if people should know.

    Related means, in this order: the same tracked object, anything on the same camera shortly
    before, or a combination that an operator described for linked cameras. Events that are only
    informational never open an incident by themselves.
    """
    rules = _combinations(db)
    incident, reason, source = _find(db, event, settings.incident_window_seconds, rules)
    is_new = incident is None
    if incident is None:
        alone = priority.assess([_weigh(event, _importance(db, event))], (), settings.type_weights)
        if alone.level == "informational":
            return None
        incident = Incident(
            number=next_number(db),
            title=f"{TITLES[event.type]}: {event.rule_name}",
            priority="informational",
            priority_reason="",
            priority_score=0,
            camera_id=event.camera_id,
            camera_name=event.camera_name,
            first_event_at=event.occurred_at,
            last_event_at=event.occurred_at,
        )
    incident.last_event_at = max(incident.last_event_at, event.occurred_at)
    incident.first_event_at = min(incident.first_event_at, event.occurred_at)
    db.add(incident)
    db.flush()
    event.incident_id, event.grouped_by = incident.id, reason
    db.add(event)
    db.flush()
    if source is not None:
        _relate(db, incident, source, event, reason, settings)
    _combine(db, incident, event, rules)
    level = _prioritise(db, incident, settings)
    if level is None:
        return None
    return Alert(
        incident=incident,
        event_id=event.id,
        severity=level,
        message=(event.summary if is_new else f"Now {level}. {event.summary}")[:400],
        status="new",
        created_at=utcnow(),
    )


def _find(
    db: Session, event: DetectionEvent, window: int, rules: list[Combination]
) -> tuple[Incident | None, str, DetectionEvent | None]:
    is_open = Incident.status.not_in(CLOSED)
    joined = select(DetectionEvent).join(Incident, DetectionEvent.incident_id == Incident.id)
    newest = DetectionEvent.occurred_at.desc()
    if event.session_id:
        numbers = [number for _, number in _seen(event).objects]
        source = db.scalar(
            joined.where(
                is_open,
                DetectionEvent.session_id == event.session_id,
                DetectionEvent.track_number.in_(numbers),
            )
            .order_by(newest)
            .limit(1)
        )
        if source is not None:
            return source.incident, "same_object", source
    since = event.occurred_at - timedelta(seconds=window)
    recent = select(Incident).where(
        is_open, Incident.camera_id == event.camera_id, Incident.last_event_at >= since
    )
    incident = db.scalar(recent.order_by(Incident.last_event_at.desc()).limit(1))
    if incident is not None and event.camera_id is not None:
        source = db.scalar(
            joined.where(Incident.id == incident.id, DetectionEvent.id != event.id)
            .order_by(newest)
            .limit(1)
        )
        return incident, "same_camera", source
    for rule in rules:
        if rule.scope != "linked_cameras" or event.camera_id is None:
            continue
        cameras = _linked(db, event.camera_id)
        since = event.occurred_at - timedelta(seconds=rule.within)
        others = db.scalars(
            joined.where(
                is_open,
                DetectionEvent.camera_id.in_(cameras),
                DetectionEvent.occurred_at >= since,
                DetectionEvent.type.in_(rule.types),
            )
            .order_by(newest)
            .limit(MAX_CONSIDERED)
        ).all()
        chain = correlation.matches(rule, _seen(event), [_seen(e) for e in others])
        if chain:
            by_id = {e.id: e for e in others}
            source = next(by_id[s.id] for s in reversed(chain) if s.id in by_id)
            return source.incident, "combination", source
    return None, "opened", None


def _relate(
    db: Session,
    incident: Incident,
    source: DetectionEvent,
    event: DetectionEvent,
    kind: str,
    settings: SettingsOut,
) -> None:
    if kind == "combination":
        return  # Told with the combination itself.
    seconds = (event.occurred_at - source.occurred_at).total_seconds()
    same_rule = (source.type, source.rule_name) == (event.type, event.rule_name)
    if correlation.is_repeat(
        _seen(event), _seen(source), same_rule, settings.repeat_window_seconds
    ):
        kind = "repeat"
    text = JOINS[kind].format(seconds=f"{abs(seconds):.0f} s")
    _add_relation(db, incident, source.id, event.id, kind, text)


def _combine(
    db: Session, incident: Incident, event: DetectionEvent, rules: list[Combination]
) -> None:
    """Record the operator's rules that this event completes. Each counts once per incident."""
    done = {name for name, _ in _applied(db, incident)}
    pending = [r for r in rules if r.name not in done and event.type in r.types]
    if not pending:
        return
    linked = _linked(db, event.camera_id) if event.camera_id else set()
    earlier = [e for e in _events(db, incident) if e.id != event.id]
    for rule in pending:
        usable = [
            _seen(e) for e in earlier if rule.scope != "linked_cameras" or e.camera_id in linked
        ]
        chain = correlation.matches(rule, _seen(event), usable)
        if chain is None:
            continue
        titles = " then " if rule.in_order else " and "
        text = f"“{rule.name}”: {titles.join(TITLES[s.type].lower() for s in chain)}"
        text += f" within {rule.within:.0f} s"
        for a, b in pairwise(chain):
            _add_relation(db, incident, a.id, b.id, "combination", text, rule.name, rule.severity)


def _add_relation(
    db: Session,
    incident: Incident,
    source: uuid.UUID,
    target: uuid.UUID,
    kind: str,
    reason: str,
    rule_name: str | None = None,
    severity: str | None = None,
) -> None:
    db.add(
        IncidentRelationship(
            incident_id=incident.id,
            source_event_id=source,
            target_event_id=target,
            kind=kind,
            reason=reason[:300],
            rule_name=rule_name,
            severity=severity,
        )
    )
    db.flush()


def _applied(db: Session, incident: Incident) -> set[tuple[str, str | None]]:
    rows = db.execute(
        select(IncidentRelationship.rule_name, IncidentRelationship.severity).where(
            IncidentRelationship.incident_id == incident.id,
            IncidentRelationship.kind == "combination",
        )
    )
    return {(name, severity) for name, severity in rows if name}


def _prioritise(db: Session, incident: Incident, settings: SettingsOut) -> str | None:
    """Update the priority. Returns the new level if it rose."""
    rows = db.execute(
        select(DetectionEvent, Zone.importance)
        .outerjoin(Zone, Zone.id == DetectionEvent.zone_id)
        .where(DetectionEvent.incident_id == incident.id)
    )
    combinations = [(name, severity) for name, severity in _applied(db, incident) if severity]
    result = priority.assess(
        [_weigh(e, importance) for e, importance in rows], combinations, settings.type_weights
    )
    before = priority.level_of(incident.priority_score)
    rises = rank(result.level) > rank(before)
    if result.score > incident.priority_score or not incident.priority_factors:
        incident.priority_score = result.score
        incident.priority_factors = [list(f) for f in result.factors]
        if incident.priority_set_by is None:
            incident.priority_reason = result.reason[:600]
            if rises:
                incident.priority = result.level
    # People hear about a rise even if somebody had fixed the priority before it happened.
    return result.level if rises else None


def _weigh(event: DetectionEvent, importance: str | None) -> priority.Weighed:
    return priority.Weighed(
        event.type, TITLES[event.type], event.rule_name, event.severity, importance or "normal"
    )


def _importance(db: Session, event: DetectionEvent) -> str | None:
    return db.scalar(select(Zone.importance).where(Zone.id == event.zone_id))


def _events(db: Session, incident: Incident) -> list[DetectionEvent]:
    return list(
        db.scalars(
            select(DetectionEvent)
            .where(DetectionEvent.incident_id == incident.id)
            .order_by(DetectionEvent.occurred_at.desc())
            .limit(MAX_CONSIDERED)
        )
    )


def _seen(event: DetectionEvent) -> Seen:
    objects: set[tuple[str, int]] = set()
    if event.session_id and event.track_number is not None:
        numbers = [event.track_number, *event.details.get("earlier_numbers", [])]
        if owner := event.details.get("owner"):
            numbers.append(owner)  # What someone leaves behind belongs with what they did.
        objects = {(str(event.session_id), n) for n in numbers}
    camera = str(event.camera_id) if event.camera_id else None
    return Seen(event.id, event.type, event.occurred_at.timestamp(), camera, frozenset(objects))


def _linked(db: Session, camera_id: uuid.UUID) -> set[uuid.UUID]:
    links = db.execute(select(CameraLink.from_camera_id, CameraLink.to_camera_id))
    return {b if a == camera_id else a for a, b in links if camera_id in (a, b)}


def _combinations(db: Session) -> list[Combination]:
    rows = db.scalars(
        select(CorrelationRule).where(CorrelationRule.is_enabled).order_by(CorrelationRule.name)
    )
    return [
        Combination(
            r.id, r.name, tuple(r.event_types), r.scope, r.window_seconds, r.in_order, r.severity
        )
        for r in rows
    ]


# Rules made by operators


def list_rules(db: Session) -> list[CorrelationRule]:
    return list(db.scalars(select(CorrelationRule).order_by(CorrelationRule.name)))


def save_rule(
    db: Session, actor: Actor, data: CorrelationRuleIn, rule_id: uuid.UUID | None = None
) -> CorrelationRule:
    rule = db.get(CorrelationRule, rule_id) if rule_id else CorrelationRule()
    if rule is None:
        raise NotFound("This rule no longer exists.")
    same_name = select(CorrelationRule.id).where(
        func.lower(CorrelationRule.name) == data.name.lower()
    )
    if rule_id:
        same_name = same_name.where(CorrelationRule.id != rule_id)
    if db.scalar(same_name):
        raise Conflict("Another rule has this name.", details={"field": "name"})
    for key, value in data.model_dump().items():
        setattr(rule, key, value)
    db.add(rule)
    db.flush()
    action = f"correlation_rules.{'update' if rule_id else 'create'}"
    audit_service.record_by(db, actor, action, ("correlation_rule", rule.id, rule.name))
    db.commit()
    return rule


def delete_rule(db: Session, actor: Actor, rule_id: uuid.UUID) -> None:
    rule = db.get(CorrelationRule, rule_id)
    if rule is None:
        raise NotFound("This rule no longer exists.")
    target = ("correlation_rule", rule.id, rule.name)
    audit_service.record_by(db, actor, "correlation_rules.delete", target)
    db.delete(rule)
    db.commit()


def relationships(
    db: Session, params: PageParams, incident_id: uuid.UUID | None = None
) -> tuple[list[IncidentRelationship], int]:
    conditions = [IncidentRelationship.incident_id == incident_id] if incident_id else []
    total = db.scalar(select(func.count(IncidentRelationship.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(IncidentRelationship)
        .where(*conditions)
        .order_by(IncidentRelationship.created_at.desc(), IncidentRelationship.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total
