"""Runtime settings that administrators can change."""

from zoneinfo import available_timezones

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SystemSetting
from app.schemas.system import SettingsIn, SettingsOut
from app.services import audit_service
from app.services.context import Actor

# Some browsers offer only old zone names, such as Asia/Calcutta, so the server has its own list.
_REGIONS = {
    "Africa",
    "America",
    "Antarctica",
    "Arctic",
    "Asia",
    "Atlantic",
    "Australia",
    "Europe",
    "Indian",
    "Pacific",
}
TIMEZONES = sorted({"UTC"} | {z for z in available_timezones() if z.split("/")[0] in _REGIONS})

DEFAULTS = SettingsOut(organization_name="IntelliGuard X", timezone="UTC")


def get_all(db: Session) -> SettingsOut:
    stored = {s.key: s.value for s in db.scalars(select(SystemSetting))}
    return SettingsOut(**{**DEFAULTS.model_dump(), **stored})


def update(db: Session, actor: Actor, data: SettingsIn) -> SettingsOut:
    current = get_all(db).model_dump()
    changes = {
        key: value
        for key, value in data.model_dump(exclude_none=True).items()
        if value != current[key]
    }
    for key, value in changes.items():
        row = db.get(SystemSetting, key)
        if row is None:
            row = SystemSetting(key=key)
            db.add(row)
        row.value = value
        row.updated_by = actor.user.id
    if changes:
        audit_service.record_by(
            db,
            actor,
            "settings.update",
            **{key: {"from": current[key], "to": value} for key, value in changes.items()},
        )
        db.commit()
    return get_all(db)
