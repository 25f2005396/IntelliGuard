"""Zones, boundaries and schedules."""

import uuid
from datetime import date, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Invalid, NotFound
from app.models import ActivityRule, Boundary, Camera, Schedule, Zone
from app.rules import behaviour, engine
from app.rules.schedule import Schedule as ActiveSchedule
from app.rules.schedule import Window
from app.schemas.security import ActivityRuleIn, BoundaryIn, ScheduleIn, ZoneIn
from app.services import audit_service, settings_service
from app.services.context import Actor
from app.vision.classes import CLASSES

LABELS: dict[type, str] = {Zone: "zone", Boundary: "boundary", ActivityRule: "activity rule"}
ACTIONS: dict[type, str] = {Zone: "zones", Boundary: "boundaries", ActivityRule: "activity_rules"}
Rules = tuple[list[engine.Zone], list[engine.Boundary], list[behaviour.ActivityRule]]


def list_rules[R: (Zone, Boundary, ActivityRule)](
    db: Session, model: type[R], camera_id: uuid.UUID | None
) -> list[R]:
    query = select(model).order_by(model.name)
    if camera_id:
        query = query.where(model.camera_id == camera_id)
    return list(db.scalars(query))


def save_rule(
    db: Session,
    actor: Actor,
    data: ZoneIn | BoundaryIn | ActivityRuleIn,
    rule_id: uuid.UUID | None = None,
) -> Any:
    model: Any = {ZoneIn: Zone, BoundaryIn: Boundary, ActivityRuleIn: ActivityRule}[type(data)]
    label = LABELS[model]
    rule = _get(db, model, rule_id) if rule_id else model()
    camera = db.get(Camera, data.camera_id)
    if camera is None:
        raise Invalid("Camera not found.", details={"field": "camera_id"})
    if rule_id and rule.camera_id != camera.id:
        raise Invalid(f"A {label} cannot move to another camera.", details={"field": "camera_id"})
    clash = select(model.id).where(
        model.camera_id == camera.id, model.name == data.name, model.id != rule_id
    )
    if db.scalar(clash):
        raise Conflict(
            f"This camera already has a {label} with that name.", details={"field": "name"}
        )
    if data.schedule_id:
        require_schedule(db, data.schedule_id)
    values = data.model_dump(mode="json") | {
        "camera_id": camera.id,
        "schedule_id": data.schedule_id,
        "classes": sorted(set(data.classes), key=list(CLASSES).index),
    }
    changes = {k: v for k, v in values.items() if getattr(rule, k) != v}
    for key, value in changes.items():
        setattr(rule, key, value)
    db.add(rule)
    db.flush()
    details: dict[str, Any] = {"camera": camera.name}
    if rule_id:
        details["changed"] = sorted(changes)
    action = f"{ACTIONS[model]}.{'update' if rule_id else 'create'}"
    audit_service.record_by(db, actor, action, (label, rule.id, rule.name), **details)
    db.commit()
    return rule


def delete_rule(
    db: Session, actor: Actor, model: type[Zone | Boundary | ActivityRule], rule_id: uuid.UUID
) -> None:
    rule = _get(db, model, rule_id)
    action = f"{ACTIONS[model]}.delete"
    audit_service.record_by(db, actor, action, (LABELS[model], rule.id, rule.name))
    db.delete(rule)
    db.commit()


def _get(db: Session, model: type, rule_id: uuid.UUID) -> Any:
    rule = db.get(model, rule_id)
    if rule is None:
        raise NotFound(f"This {LABELS[model]} no longer exists.")
    return rule


def list_schedules(db: Session) -> list[Schedule]:
    return list(db.scalars(select(Schedule).order_by(Schedule.name)))


def require_schedule(db: Session, schedule_id: uuid.UUID) -> Schedule:
    schedule = db.get(Schedule, schedule_id)
    if schedule is None:
        raise Invalid("Choose an existing schedule.", details={"field": "schedule_id"})
    return schedule


def save_schedule(
    db: Session, actor: Actor, data: ScheduleIn, schedule_id: uuid.UUID | None = None
) -> Schedule:
    schedule = db.get(Schedule, schedule_id) if schedule_id else Schedule()
    if schedule is None:
        raise NotFound("This schedule no longer exists.")
    if db.scalar(select(Schedule.id).where(Schedule.name == data.name, Schedule.id != schedule_id)):
        raise Conflict("A schedule with that name already exists.", details={"field": "name"})
    for key, value in data.model_dump(mode="json").items():
        setattr(schedule, key, value)
    db.add(schedule)
    db.flush()
    action = "schedules.update" if schedule_id else "schedules.create"
    audit_service.record_by(db, actor, action, ("schedule", schedule.id, schedule.name))
    db.commit()
    return schedule


def delete_schedule(db: Session, actor: Actor, schedule_id: uuid.UUID) -> None:
    schedule = db.get(Schedule, schedule_id)
    if schedule is None:
        raise NotFound("This schedule no longer exists.")
    users = [
        name
        for model in (Zone, Boundary, ActivityRule, Camera)
        for name in db.scalars(select(model.name).where(model.schedule_id == schedule_id))
    ]
    if users:
        raise Conflict(f"Still used by {', '.join(users[:3])}{' and others' * (len(users) > 3)}.")
    audit_service.record_by(db, actor, "schedules.delete", ("schedule", schedule.id, schedule.name))
    db.delete(schedule)
    db.commit()


def active_rules(db: Session) -> dict[str, Rules]:
    """Enabled rules of every camera with detection, in the form the rule engine uses."""
    timezone = settings_service.get_all(db).timezone
    schedules = {
        s.id: ActiveSchedule(
            s.name,
            timezone,
            tuple(
                Window(
                    frozenset(w["days"]),
                    time.fromisoformat(w["start"]),
                    time.fromisoformat(w["end"]),
                )
                for w in s.windows
            ),
            tuple((date.fromisoformat(e["date"]), e["active"]) for e in s.exceptions),
        )
        for s in list_schedules(db)
    }
    rules: dict[str, Rules] = {}
    detecting = select(Camera.id, Camera.schedule_id).where(Camera.detection_enabled)
    cameras = dict(db.execute(detecting).tuples().all())

    def common(rule: Zone | Boundary | ActivityRule) -> dict[str, Any]:
        chosen = {"always": None, "own": rule.schedule_id}.get(
            rule.schedule_mode, cameras[rule.camera_id]
        )
        return {
            "id": rule.id,
            "name": rule.name,
            "classes": frozenset(rule.classes),
            "severity": rule.severity,
            "schedule": schedules[chosen] if chosen else None,
        }

    for zone in db.scalars(select(Zone).where(Zone.is_enabled, Zone.camera_id.in_(cameras))):
        rules.setdefault(str(zone.camera_id), ([], [], []))[0].append(
            engine.Zone(
                **common(zone),
                polygon=tuple((x, y) for x, y in zone.polygon),
                restricted=zone.kind == "restricted",
                dwell_seconds=zone.dwell_seconds,
            )
        )
    for boundary in db.scalars(
        select(Boundary).where(Boundary.is_enabled, Boundary.camera_id.in_(cameras))
    ):
        (x1, y1), (x2, y2) = boundary.line
        rules.setdefault(str(boundary.camera_id), ([], [], []))[1].append(
            engine.Boundary(
                **common(boundary),
                line=((x1, y1), (x2, y2)),
                direction=boundary.direction,
            )
        )
    for rule in db.scalars(
        select(ActivityRule).where(ActivityRule.is_enabled, ActivityRule.camera_id.in_(cameras))
    ):
        rules.setdefault(str(rule.camera_id), ([], [], []))[2].append(
            behaviour.ActivityRule(
                **common(rule),
                kind=rule.kind,
                seconds=rule.seconds or 0,
                min_confidence=rule.min_confidence,
            )
        )
    return rules
