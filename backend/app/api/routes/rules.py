"""Zones, boundaries and schedules. Every change takes effect at once."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import AppRuntime, Db, requires
from app.core.permissions import Perm
from app.models import ActivityRule, Boundary, Zone
from app.schemas.security import (
    ActivityRuleIn,
    ActivityRuleOut,
    BoundaryIn,
    BoundaryOut,
    ScheduleIn,
    ScheduleOut,
    ZoneIn,
    ZoneOut,
)
from app.services import rule_service
from app.services.context import Actor

router = APIRouter(tags=["rules"])
Viewer = Annotated[Actor, Depends(requires(Perm.CAMERAS_VIEW))]
Manager = Annotated[Actor, Depends(requires(Perm.ZONES_MANAGE))]


@router.get("/zones")
def list_zones(_: Viewer, db: Db, camera_id: uuid.UUID | None = None) -> list[ZoneOut]:
    return [ZoneOut.model_validate(z) for z in rule_service.list_rules(db, Zone, camera_id)]


@router.post("/zones", status_code=201)
def create_zone(data: ZoneIn, actor: Manager, db: Db, runtime: AppRuntime) -> ZoneOut:
    zone = rule_service.save_rule(db, actor, data)
    runtime.reload()
    return ZoneOut.model_validate(zone)


@router.put("/zones/{zone_id}")
def update_zone(
    zone_id: uuid.UUID, data: ZoneIn, actor: Manager, db: Db, runtime: AppRuntime
) -> ZoneOut:
    zone = rule_service.save_rule(db, actor, data, zone_id)
    runtime.reload()
    return ZoneOut.model_validate(zone)


@router.delete("/zones/{zone_id}", status_code=204)
def delete_zone(zone_id: uuid.UUID, actor: Manager, db: Db, runtime: AppRuntime) -> None:
    rule_service.delete_rule(db, actor, Zone, zone_id)
    runtime.reload()


@router.get("/boundaries")
def list_boundaries(_: Viewer, db: Db, camera_id: uuid.UUID | None = None) -> list[BoundaryOut]:
    rows = rule_service.list_rules(db, Boundary, camera_id)
    return [BoundaryOut.model_validate(b) for b in rows]


@router.post("/boundaries", status_code=201)
def create_boundary(data: BoundaryIn, actor: Manager, db: Db, runtime: AppRuntime) -> BoundaryOut:
    boundary = rule_service.save_rule(db, actor, data)
    runtime.reload()
    return BoundaryOut.model_validate(boundary)


@router.put("/boundaries/{boundary_id}")
def update_boundary(
    boundary_id: uuid.UUID, data: BoundaryIn, actor: Manager, db: Db, runtime: AppRuntime
) -> BoundaryOut:
    boundary = rule_service.save_rule(db, actor, data, boundary_id)
    runtime.reload()
    return BoundaryOut.model_validate(boundary)


@router.delete("/boundaries/{boundary_id}", status_code=204)
def delete_boundary(boundary_id: uuid.UUID, actor: Manager, db: Db, runtime: AppRuntime) -> None:
    rule_service.delete_rule(db, actor, Boundary, boundary_id)
    runtime.reload()


@router.get("/activity-rules")
def list_activity_rules(
    _: Viewer, db: Db, camera_id: uuid.UUID | None = None
) -> list[ActivityRuleOut]:
    rows = rule_service.list_rules(db, ActivityRule, camera_id)
    return [ActivityRuleOut.model_validate(r) for r in rows]


@router.post("/activity-rules", status_code=201)
def create_activity_rule(
    data: ActivityRuleIn, actor: Manager, db: Db, runtime: AppRuntime
) -> ActivityRuleOut:
    rule = rule_service.save_rule(db, actor, data)
    runtime.reload()
    return ActivityRuleOut.model_validate(rule)


@router.put("/activity-rules/{rule_id}")
def update_activity_rule(
    rule_id: uuid.UUID, data: ActivityRuleIn, actor: Manager, db: Db, runtime: AppRuntime
) -> ActivityRuleOut:
    rule = rule_service.save_rule(db, actor, data, rule_id)
    runtime.reload()
    return ActivityRuleOut.model_validate(rule)


@router.delete("/activity-rules/{rule_id}", status_code=204)
def delete_activity_rule(rule_id: uuid.UUID, actor: Manager, db: Db, runtime: AppRuntime) -> None:
    rule_service.delete_rule(db, actor, ActivityRule, rule_id)
    runtime.reload()


@router.get("/schedules")
def list_schedules(_: Viewer, db: Db) -> list[ScheduleOut]:
    return [ScheduleOut.model_validate(s) for s in rule_service.list_schedules(db)]


@router.post("/schedules", status_code=201)
def create_schedule(data: ScheduleIn, actor: Manager, db: Db) -> ScheduleOut:
    return ScheduleOut.model_validate(rule_service.save_schedule(db, actor, data))


@router.put("/schedules/{schedule_id}")
def update_schedule(
    schedule_id: uuid.UUID, data: ScheduleIn, actor: Manager, db: Db, runtime: AppRuntime
) -> ScheduleOut:
    schedule = rule_service.save_schedule(db, actor, data, schedule_id)
    runtime.reload()
    return ScheduleOut.model_validate(schedule)


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: uuid.UUID, actor: Manager, db: Db) -> None:
    rule_service.delete_schedule(db, actor, schedule_id)
