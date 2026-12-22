"""Floor plans with the cameras and areas drawn on them."""

import io
import logging
import uuid
from datetime import timedelta
from pathlib import Path

from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, Invalid, NotFound
from app.database.base import utcnow
from app.models import (
    Camera,
    CameraPlacement,
    DetectionEvent,
    FloorArea,
    FloorPlan,
    Incident,
    Zone,
)
from app.schemas.site import (
    FloorPlanIn,
    FloorPlanOut,
    LayoutIn,
    MapEventOut,
    MapIncidentOut,
    MapStateOut,
)
from app.services import audit_service, incident_service
from app.services.context import Actor

logger = logging.getLogger("intelliguard.floors")
MAX_PIXELS = 40_000_000
MAX_SIDE = 3000
MAX_EVENTS = 100


def list_plans(db: Session) -> list[FloorPlan]:
    return list(db.scalars(select(FloorPlan).order_by(FloorPlan.level, FloorPlan.name)))


def get(db: Session, plan_id: uuid.UUID) -> FloorPlan:
    plan = db.get(FloorPlan, plan_id)
    if plan is None:
        raise NotFound("This floor plan no longer exists.")
    return plan


def to_out(plan: FloorPlan) -> FloorPlanOut:
    return FloorPlanOut.model_validate(
        {
            **{c.key: getattr(plan, c.key) for c in FloorPlan.__table__.columns},
            "has_picture": plan.storage_key is not None,
            "placements": plan.placements,
            "areas": plan.areas,
        }
    )


def save(
    db: Session, actor: Actor, data: FloorPlanIn, plan_id: uuid.UUID | None = None
) -> FloorPlan:
    taken = db.scalar(select(FloorPlan.id).where(FloorPlan.name == data.name))
    if taken and taken != plan_id:
        raise Conflict("Another floor plan has this name.", details={"field": "name"})
    plan = get(db, plan_id) if plan_id else FloorPlan()
    plan.name, plan.level = data.name, data.level
    db.add(plan)
    db.flush()
    action = "floor_plans.update" if plan_id else "floor_plans.create"
    audit_service.record_by(db, actor, action, ("floor_plan", plan.id, plan.name))
    db.commit()
    return plan


def remove(db: Session, actor: Actor, plan_id: uuid.UUID) -> None:
    plan = get(db, plan_id)
    key = plan.storage_key
    audit_service.record_by(db, actor, "floor_plans.delete", ("floor_plan", plan.id, plan.name))
    db.delete(plan)
    db.commit()
    _delete_file(key)


def set_picture(db: Session, actor: Actor, plan_id: uuid.UUID, data: bytes) -> FloorPlan:
    """Draws the picture anew, so nothing but its pixels is kept."""
    plan = get(db, plan_id)
    wrong = Invalid(
        "Use a PNG or JPEG picture of at most 40 megapixels.", details={"field": "picture"}
    )
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as picture:
            if picture.width * picture.height > MAX_PIXELS:
                raise wrong  # Known from the header, before anything is unpacked.
            clean = ImageOps.exif_transpose(picture).convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise wrong from error
    clean.thumbnail((MAX_SIDE, MAX_SIDE))
    sheet = Image.new("RGB", clean.size, "white")
    sheet.paste(clean, mask=clean.getchannel("A"))
    old, plan.storage_key = plan.storage_key, f"floor-plans/{uuid.uuid4()}.png"
    path = get_settings().storage_dir / plan.storage_key
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, "PNG")
    plan.width, plan.height = sheet.size
    audit_service.record_by(db, actor, "floor_plans.picture", ("floor_plan", plan.id, plan.name))
    db.commit()
    _delete_file(old)
    return plan


def picture_of(db: Session, plan_id: uuid.UUID) -> Path:
    plan = get(db, plan_id)
    path = get_settings().storage_dir / plan.storage_key if plan.storage_key else None
    if path is None or not path.is_file():
        raise NotFound("This floor plan has no picture.")
    return path


def _delete_file(key: str | None) -> None:
    if key:
        try:
            (get_settings().storage_dir / key).unlink(missing_ok=True)
        except OSError:  # Windows refuses while someone is downloading it.
            logger.warning("a floor plan picture could not be removed")


def save_layout(db: Session, actor: Actor, plan_id: uuid.UUID, data: LayoutIn) -> FloorPlan:
    plan = get(db, plan_id)
    ids = [p.camera_id for p in data.placements]
    known = set(db.scalars(select(Camera.id).where(Camera.id.in_(ids))))
    if set(ids) - known:
        raise Invalid("One of the cameras no longer exists.", details={"field": "placements"})
    elsewhere = db.execute(
        select(Camera.name, FloorPlan.name)
        .join(CameraPlacement, CameraPlacement.camera_id == Camera.id)
        .join(FloorPlan, FloorPlan.id == CameraPlacement.floor_plan_id)
        .where(Camera.id.in_(ids), FloorPlan.id != plan_id)
    ).first()
    if elsewhere:
        raise Conflict(f"{elsewhere[0]} is already on the plan “{elsewhere[1]}”.")
    zones = {a.zone_id for a in data.areas if a.zone_id}
    if zones - set(db.scalars(select(Zone.id).where(Zone.id.in_(zones)))):
        raise Invalid("One of the zones no longer exists.", details={"field": "areas"})
    plan.placements.clear()
    plan.areas.clear()
    db.flush()  # Removed first, because a camera can be placed only once.
    plan.placements = [CameraPlacement(**p.model_dump()) for p in data.placements]
    plan.areas = [
        FloorArea(**a.model_dump(exclude={"polygon"}), polygon=[list(p) for p in a.polygon])
        for a in data.areas
    ]
    plan.updated_at = utcnow()
    audit_service.record_by(
        db,
        actor,
        "floor_plans.layout",
        ("floor_plan", plan.id, plan.name),
        cameras=len(ids),
        areas=len(data.areas),
    )
    db.commit()
    return plan


def state(db: Session, plan_id: uuid.UUID) -> MapStateOut:
    """Open incidents and the events of the last day at the cameras on this plan."""
    plan = get(db, plan_id)
    cameras = [p.camera_id for p in plan.placements]
    areas = {str(a.zone_id): a.id for a in plan.areas if a.zone_id}
    open_ones = db.scalars(
        select(Incident)
        .where(Incident.camera_id.in_(cameras), Incident.status.not_in(incident_service.CLOSED))
        .order_by(Incident.last_event_at.desc())
        .limit(MAX_EVENTS)
    ).all()
    latest: dict[uuid.UUID, DetectionEvent] = {}
    for event in db.scalars(
        select(DetectionEvent)
        .where(DetectionEvent.incident_id.in_([i.id for i in open_ones]))
        .order_by(DetectionEvent.occurred_at)
    ):
        if event.incident_id:
            latest[event.incident_id] = event
    events = db.scalars(
        select(DetectionEvent)
        .where(
            DetectionEvent.camera_id.in_(cameras),
            DetectionEvent.occurred_at >= utcnow() - timedelta(days=1),
        )
        .order_by(DetectionEvent.occurred_at.desc())
        .limit(MAX_EVENTS)
    )

    def area(event: DetectionEvent | None) -> uuid.UUID | None:
        return areas.get(str(event.zone_id)) if event else None

    return MapStateOut(
        incidents=[
            MapIncidentOut(
                incident_id=i.id,
                number=i.number,
                title=i.title,
                priority=i.priority,  # type: ignore[arg-type]
                status=i.status,  # type: ignore[arg-type]
                camera_id=i.camera_id,  # type: ignore[arg-type]
                area_id=area(latest.get(i.id)),
                last_event_at=i.last_event_at,
            )
            for i in open_ones
        ],
        events=[
            MapEventOut(
                event_id=e.id,
                incident_id=e.incident_id,
                summary=e.summary,
                severity=e.severity,  # type: ignore[arg-type]
                camera_id=e.camera_id,  # type: ignore[arg-type]
                area_id=area(e),
                occurred_at=e.occurred_at,
            )
            for e in events
        ],
    )
