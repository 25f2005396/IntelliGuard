from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app.api.deps import AppRuntime, Db, Paging, requires
from app.core.permissions import Perm
from app.schemas.common import Page
from app.schemas.system import (
    AuditOut,
    ErrorOut,
    HistoryPointOut,
    ModelOut,
    SettingsIn,
    SettingsOut,
    SystemStatusOut,
)
from app.services import (
    audit_service,
    detection_service,
    monitor_service,
    settings_service,
    system_service,
)
from app.services.context import Actor

router = APIRouter(tags=["system"])


@router.get("/settings", dependencies=[Depends(requires(Perm.SETTINGS_READ))])
def get_settings(db: Db) -> SettingsOut:
    return settings_service.get_all(db)


@router.get("/settings/timezones", dependencies=[Depends(requires(Perm.SETTINGS_READ))])
def list_timezones() -> list[str]:
    return settings_service.TIMEZONES


@router.patch("/settings")
def update_settings(
    data: SettingsIn,
    actor: Annotated[Actor, Depends(requires(Perm.SETTINGS_MANAGE))],
    db: Db,
    runtime: AppRuntime,
) -> SettingsOut:
    if data.detection_model:
        detection_service.require_installed(data.detection_model)
    if data.pose_model:
        detection_service.require_installed(data.pose_model, "pose_model")
    if data.face_recognition:
        detection_service.require_face_models()
    result = settings_service.update(db, actor, data)
    runtime.supervisor.set_detector(detection_service.detector_config(db))
    runtime.reload()
    return result


@router.get("/models", dependencies=[Depends(requires(Perm.SETTINGS_READ))])
def list_models() -> list[ModelOut]:
    return detection_service.list_models()


@router.get("/audit-logs", dependencies=[Depends(requires(Perm.AUDIT_READ))])
def audit_logs(
    db: Db,
    paging: Paging,
    action: Annotated[str | None, Query(max_length=64)] = None,
    actor: Annotated[str | None, Query(max_length=254)] = None,
    outcome: Literal["success", "failure"] | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> Page[AuditOut]:
    rows, total = audit_service.search(
        db, paging, action=action, actor=actor, outcome=outcome, since=since, until=until
    )
    return Page(
        items=[AuditOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/system/status", dependencies=[Depends(requires(Perm.SYSTEM_READ))])
def system_status(db: Db, runtime: AppRuntime) -> SystemStatusOut:
    return system_service.get_status(db, runtime)


@router.get("/system/history", dependencies=[Depends(requires(Perm.SYSTEM_READ))])
def system_history(
    db: Db, hours: Annotated[int, Query(ge=1, le=24 * 90)] = 24
) -> list[HistoryPointOut]:
    return monitor_service.history(db, hours)


@router.get("/system/errors", dependencies=[Depends(requires(Perm.SYSTEM_READ))])
def system_errors(db: Db, paging: Paging) -> Page[ErrorOut]:
    rows, total = monitor_service.errors(db, paging)
    return Page(
        items=[ErrorOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.delete("/system/errors", status_code=204)
def forget_errors(actor: Annotated[Actor, Depends(requires(Perm.SETTINGS_MANAGE))], db: Db) -> None:
    count = monitor_service.forget_errors(db)
    audit_service.record_by(db, actor, "system.forget_errors", count=count)
    db.commit()
