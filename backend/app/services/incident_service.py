"""Events, incidents and alerts: what was recorded and what people did about it."""

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from operator import eq, ge, lt
from typing import Any

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Invalid, NotFound
from app.core.permissions import Perm
from app.database.base import utcnow
from app.models import (
    Alert,
    DetectionEvent,
    Incident,
    IncidentActivity,
    Role,
    User,
)
from app.models.identity import role_permissions
from app.models.security import SEVERITIES
from app.rules.engine import Finding
from app.rules.explain import TITLES
from app.schemas.common import PageParams
from app.schemas.security import AlertOut, AlertSummaryOut, IncidentOut
from app.services import audit_service
from app.services.context import Actor

CLOSED = ("resolved", "false_positive")
MAX_EVENTS = 200
# Reopening is allowed, because a wrong decision must be correctable.
NEXT_STATUSES = {
    "new": {"acknowledged", "investigating", "resolved", "false_positive"},
    "acknowledged": {"investigating", "resolved", "false_positive"},
    "investigating": {"resolved", "false_positive"},
    "resolved": {"investigating"},
    "false_positive": {"investigating"},
}
STATUS_NAMES = {
    "new": "New",
    "acknowledged": "Acknowledged",
    "investigating": "Under investigation",
    "resolved": "Resolved",
    "false_positive": "False positive",
}


# Grouping, used when an event is recorded


def assign_incident(
    db: Session, event: DetectionEvent, finding: Finding, window_seconds: int
) -> Alert | None:
    """Join a related open incident or open a new one. Returns an alert if people should know.

    Related means the same tracked object, or anything on the same camera shortly before.
    Informational events never open an incident by themselves.
    """
    numbers = [event.track_number, *finding.details.get("earlier_numbers", [])]
    if owner := finding.details.get("owner"):
        numbers.append(owner)  # What someone leaves behind belongs with what they did.
    is_open = Incident.status.not_in(CLOSED)
    incident = db.scalar(
        select(Incident)
        .join(DetectionEvent, DetectionEvent.incident_id == Incident.id)
        .where(
            is_open,
            DetectionEvent.session_id == event.session_id,
            DetectionEvent.track_number.in_(numbers),
        )
        .order_by(Incident.last_event_at.desc())
        .limit(1)
    )
    reason = "same_object"
    if incident is None:
        reason = "same_camera"
        incident = db.scalar(
            select(Incident)
            .where(
                is_open,
                Incident.camera_id == event.camera_id,
                Incident.last_event_at >= event.occurred_at - timedelta(seconds=window_seconds),
            )
            .order_by(Incident.last_event_at.desc())
            .limit(1)
        )
    is_new = incident is None
    if incident is None:
        if event.severity == "informational":
            return None
        reason = "opened"
        incident = Incident(
            number=(db.scalar(select(func.max(Incident.number))) or 0) + 1,
            title=f"{TITLES[event.type]}: {event.rule_name}",
            priority="informational",
            camera_id=event.camera_id,
            camera_name=event.camera_name,
            first_event_at=event.occurred_at,
            last_event_at=event.occurred_at,
        )
    rises = rank(event.severity) > rank(incident.priority)
    if rises:
        incident.priority = event.severity
        incident.priority_reason = (
            f"“{event.rule_name}” is set to {event.severity}, the highest of all events so far."
        )
    incident.last_event_at = max(incident.last_event_at, event.occurred_at)
    incident.first_event_at = min(incident.first_event_at, event.occurred_at)
    db.add(incident)
    db.flush()
    event.incident_id, event.grouped_by = incident.id, reason
    if not rises:
        return None
    alert = Alert(
        incident=incident,
        event_id=event.id,
        severity=event.severity,
        message=event.summary if is_new else f"Now {event.severity}. {event.summary}",
        status="new",
        created_at=utcnow(),
    )
    return alert


def rank(severity: str) -> int:
    return SEVERITIES.index(severity)


# Reading


def list_events(
    db: Session,
    params: PageParams,
    *,
    camera_id: uuid.UUID | None = None,
    kind: str | None = None,
    severity: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[list[DetectionEvent], int]:
    conditions = _present(
        (camera_id, DetectionEvent.camera_id, eq),
        (kind, DetectionEvent.type, eq),
        (severity, DetectionEvent.severity, eq),
        (since, DetectionEvent.occurred_at, ge),
        (until, DetectionEvent.occurred_at, lt),
    )
    return _page(db, DetectionEvent, conditions, params, DetectionEvent.occurred_at.desc())


def get_event(db: Session, event_id: uuid.UUID) -> DetectionEvent:
    event = db.get(DetectionEvent, event_id)
    if event is None:
        raise NotFound("This event no longer exists.")
    return event


def list_incidents(
    db: Session,
    params: PageParams,
    *,
    status: str | None = None,
    priority: str | None = None,
    camera_id: uuid.UUID | None = None,
    assignee_id: uuid.UUID | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[list[IncidentOut], int]:
    """`status` may also be "open", for everything that still needs attention."""
    conditions = _present(
        (camera_id, Incident.camera_id, eq),
        (priority, Incident.priority, eq),
        (assignee_id, Incident.assignee_id, eq),
        (since, Incident.last_event_at, ge),
        (until, Incident.first_event_at, lt),
    )
    if status == "open":
        conditions.append(Incident.status.not_in(CLOSED))
    elif status:
        conditions.append(Incident.status == status)
    if search:
        number = search.lstrip("#")
        match = Incident.title.icontains(search, autoescape=True) | Incident.camera_name.icontains(
            search, autoescape=True
        )
        conditions.append(match | (Incident.number == int(number)) if number.isdecimal() else match)
    rows, total = _page(db, Incident, conditions, params, Incident.last_event_at.desc())
    return with_counts(db, rows), total


def with_counts(db: Session, incidents: Sequence[Incident]) -> list[IncidentOut]:
    counts = dict(
        db.execute(
            select(DetectionEvent.incident_id, func.count(DetectionEvent.id))
            .where(DetectionEvent.incident_id.in_([i.id for i in incidents]))
            .group_by(DetectionEvent.incident_id)
        )
        .tuples()
        .all()
    )
    return [
        IncidentOut.model_validate(i).model_copy(update={"event_count": counts.get(i.id, 0)})
        for i in incidents
    ]


def get_incident(db: Session, incident_id: uuid.UUID) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise NotFound("This incident no longer exists.")
    return incident


def events_of(db: Session, incident_id: uuid.UUID) -> list[DetectionEvent]:
    newest = db.scalars(
        select(DetectionEvent)
        .where(DetectionEvent.incident_id == incident_id)
        .order_by(DetectionEvent.occurred_at.desc(), DetectionEvent.id)
        .limit(MAX_EVENTS)
    )
    return list(newest)[::-1]


def activity_of(db: Session, incident_id: uuid.UUID) -> list[IncidentActivity]:
    return list(
        db.scalars(
            select(IncidentActivity)
            .where(IncidentActivity.incident_id == incident_id)
            .order_by(IncidentActivity.created_at)
        )
    )


def list_alerts(
    db: Session,
    params: PageParams,
    *,
    status: str | None = None,
    severity: str | None = None,
    incident_id: uuid.UUID | None = None,
) -> tuple[list[AlertOut], int]:
    conditions = _present(
        (status, Alert.status, eq),
        (severity, Alert.severity, eq),
        (incident_id, Alert.incident_id, eq),
    )
    rows, total = _page(db, Alert, conditions, params, Alert.created_at.desc())
    return [alert_out(a) for a in rows], total


def alert_out(alert: Alert) -> AlertOut:
    incident = alert.incident
    return AlertOut(
        id=alert.id,
        incident_id=incident.id,
        incident_number=incident.number,
        camera_id=incident.camera_id,
        camera_name=incident.camera_name,
        title=incident.title,
        severity=alert.severity,  # type: ignore[arg-type]
        message=alert.message,
        status=alert.status,  # type: ignore[arg-type]
        created_at=alert.created_at,
        acknowledged_at=alert.acknowledged_at,
        acknowledged_by=alert.acknowledged_by.full_name if alert.acknowledged_by else None,
        resolved_at=alert.resolved_at,
        assignee=incident.assignee.full_name if incident.assignee else None,
    )


def alert_summary(db: Session) -> AlertSummaryOut:
    worst_first = case({name: i for i, name in enumerate(SEVERITIES)}, value=Alert.severity).desc()
    newest = db.scalars(
        select(Alert)
        .where(Alert.status == "new")
        .order_by(worst_first, Alert.created_at.desc())
        .limit(50)
    )
    return AlertSummaryOut(
        unacknowledged=db.scalar(select(func.count(Alert.id)).where(Alert.status == "new")) or 0,
        open_incidents=db.scalar(
            select(func.count(Incident.id)).where(Incident.status.not_in(CLOSED))
        )
        or 0,
        newest=[alert_out(a) for a in newest],
    )


# Changes made by people


def set_status(
    db: Session, actor: Actor, incident_id: uuid.UUID, status: str, note: str | None = None
) -> Incident:
    incident = get_incident(db, incident_id)
    before = incident.status
    if before == status:
        return incident  # Two people acted at the same time and agree.
    if status not in NEXT_STATUSES[before]:
        raise Conflict(
            f"An incident that is “{STATUS_NAMES[before]}” cannot become “{STATUS_NAMES[status]}”."
        )
    incident.status = status
    incident.closed_at = utcnow() if status in CLOSED else None
    if status == "false_positive":
        incident.confirmed_at = incident.confirmed_by = None
    _update_alerts(db, actor, incident)
    _note(db, actor, incident, "status", f"{STATUS_NAMES[before]} → {STATUS_NAMES[status]}")
    if note:
        _note(db, actor, incident, "note", note)
    _audit(db, actor, incident, "status", status={"from": before, "to": status})
    db.commit()
    return incident


def _update_alerts(db: Session, actor: Actor, incident: Incident) -> None:
    """Alerts follow their incident, so nobody has to deal with the same matter twice."""
    now = utcnow()
    mine = update(Alert).where(Alert.incident_id == incident.id)
    db.execute(
        mine.where(Alert.status == "new").values(
            status="acknowledged", acknowledged_at=now, acknowledged_by_id=actor.user.id
        )
    )
    if incident.status in CLOSED:
        db.execute(
            mine.where(Alert.status == "acknowledged").values(status="resolved", resolved_at=now)
        )
    db.expire_all()


def acknowledge_alert(db: Session, actor: Actor, alert_id: uuid.UUID) -> Alert:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise NotFound("This alert no longer exists.")
    incident = alert.incident
    if incident.status == "new":
        set_status(db, actor, incident.id, "acknowledged")
    elif alert.status == "new":
        # The incident became more serious after someone had already acknowledged it.
        _update_alerts(db, actor, incident)
        _note(db, actor, incident, "status", f"Acknowledged: {alert.severity} alert")
        _audit(db, actor, incident, "acknowledge_alert", severity=alert.severity)
        db.commit()
    return alert


def add_note(db: Session, actor: Actor, incident_id: uuid.UUID, text: str) -> Incident:
    incident = get_incident(db, incident_id)
    _note(db, actor, incident, "note", text)
    # The text stays out of the audit log, which more people can read.
    _audit(db, actor, incident, "note")
    db.commit()
    return incident


def assign(
    db: Session, actor: Actor, incident_id: uuid.UUID, assignee_id: uuid.UUID | None
) -> Incident:
    incident = get_incident(db, incident_id)
    person = None
    if assignee_id:
        person = next((u for u in assignees(db) if u.id == assignee_id), None)
        if person is None:
            raise Invalid(
                "Choose an active user who may handle incidents.", details={"field": "assignee_id"}
            )
    if incident.assignee_id != assignee_id:
        before = incident.assignee.username if incident.assignee else None
        incident.assignee = person
        text = f"Assigned to {person.full_name}" if person else "Assignment removed"
        _note(db, actor, incident, "assignment", text)
        after = person.username if person else None
        _audit(db, actor, incident, "assign", assignee={"from": before, "to": after})
        db.commit()
    return incident


def confirm(db: Session, actor: Actor, incident_id: uuid.UUID) -> Incident:
    """A person states that this was a real security incident. The software never does."""
    incident = get_incident(db, incident_id)
    if incident.status == "false_positive":
        raise Conflict("This was marked as a false positive. Reopen it first.")
    if incident.confirmed_at is None:
        incident.confirmed_at, incident.confirmed_by = utcnow(), actor.user
        _note(db, actor, incident, "confirmation", "Confirmed as a security incident")
        _audit(db, actor, incident, "confirm")
        db.commit()
        if incident.status == "new":
            set_status(db, actor, incident_id, "acknowledged")
    return incident


def set_keep_evidence(db: Session, actor: Actor, incident_id: uuid.UUID, keep: bool) -> Incident:
    incident = get_incident(db, incident_id)
    if incident.keep_evidence != keep:
        incident.keep_evidence = keep
        text = "Exempted from automatic removal" if keep else "Automatic removal applies again"
        _note(db, actor, incident, "retention", text)
        _audit(db, actor, incident, "keep_evidence", keep=keep)
        db.commit()
    return incident


def assignees(db: Session) -> list[User]:
    """Active users who may handle incidents."""
    return list(
        db.scalars(
            select(User)
            .join(Role, Role.id == User.role_id)
            .join(role_permissions, role_permissions.c.role_id == Role.id)
            .where(
                User.is_active,
                role_permissions.c.permission_key == Perm.INCIDENTS_MANAGE.value,
            )
            .order_by(User.full_name)
        )
    )


def _note(db: Session, actor: Actor, incident: Incident, kind: str, text: str) -> None:
    db.add(
        IncidentActivity(
            incident_id=incident.id,
            kind=kind,
            text=text,
            author_id=actor.user.id,
            author_label=actor.user.full_name,
            created_at=utcnow(),
        )
    )


def _audit(db: Session, actor: Actor, incident: Incident, action: str, **details: Any) -> None:
    target = ("incident", incident.id, f"#{incident.number} {incident.title}")
    audit_service.record_by(db, actor, f"incidents.{action}", target, **details)


def _present(*filters: tuple[Any, Any, Callable[[Any, Any], Any]]) -> list[Any]:
    """Conditions for the filters that were given a value."""
    return [compare(column, value) for value, column, compare in filters if value is not None]


def _page(
    db: Session, model: Any, conditions: list[Any], params: PageParams, order: Any
) -> tuple[list[Any], int]:
    total = db.scalar(select(func.count(model.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(model)
        .where(*conditions)
        .order_by(order, model.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total
