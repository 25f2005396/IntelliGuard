"""The map of the site, and how people move through it."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from pydantic import AwareDatetime
from starlette.concurrency import run_in_threadpool

from app.api.deps import Db, requires
from app.core.errors import Invalid
from app.core.permissions import Perm
from app.database.session import new_session
from app.schemas.site import FloorPlanIn, FloorPlanOut, HeatmapOut, LayoutIn, MapStateOut, Subject
from app.services import camera_service, floor_service, movement_service
from app.services.context import Actor

router = APIRouter(tags=["site"])
# The Next.js proxy cuts off requests above 10 MB.
MAX_PICTURE = 8 * 1024 * 1024
Viewer = Annotated[Actor, Depends(requires(Perm.CAMERAS_VIEW))]
IncidentViewer = Annotated[Actor, Depends(requires(Perm.INCIDENTS_VIEW))]
Manager = Annotated[Actor, Depends(requires(Perm.CAMERAS_MANAGE))]
Analyst = Annotated[Actor, Depends(requires(Perm.ANALYTICS_VIEW))]


@router.get("/floor-plans")
def list_plans(_: Viewer, db: Db) -> list[FloorPlanOut]:
    return [floor_service.to_out(p) for p in floor_service.list_plans(db)]


@router.post("/floor-plans", status_code=201)
def create_plan(data: FloorPlanIn, actor: Manager, db: Db) -> FloorPlanOut:
    return floor_service.to_out(floor_service.save(db, actor, data))


@router.put("/floor-plans/{plan_id}")
def update_plan(plan_id: uuid.UUID, data: FloorPlanIn, actor: Manager, db: Db) -> FloorPlanOut:
    return floor_service.to_out(floor_service.save(db, actor, data, plan_id))


@router.delete("/floor-plans/{plan_id}", status_code=204)
def delete_plan(plan_id: uuid.UUID, actor: Manager, db: Db) -> None:
    floor_service.remove(db, actor, plan_id)


@router.put("/floor-plans/{plan_id}/layout")
def save_layout(plan_id: uuid.UUID, data: LayoutIn, actor: Manager, db: Db) -> FloorPlanOut:
    """Replaces all cameras and areas on the plan at once."""
    return floor_service.to_out(floor_service.save_layout(db, actor, plan_id, data))


@router.put("/floor-plans/{plan_id}/picture")
async def set_picture(plan_id: uuid.UUID, request: Request, actor: Manager) -> FloorPlanOut:
    """The request body is a PNG or JPEG."""
    picture = bytearray()
    async for chunk in request.stream():
        picture += chunk
        if len(picture) > MAX_PICTURE:
            raise Invalid("Use a picture of at most 8 MB.", details={"field": "picture"})

    def save() -> FloorPlanOut:
        with new_session() as db:
            return floor_service.to_out(
                floor_service.set_picture(db, actor, plan_id, bytes(picture))
            )

    return await run_in_threadpool(save)


@router.get("/floor-plans/{plan_id}/picture", response_class=FileResponse)
def picture(plan_id: uuid.UUID, _: Viewer, db: Db) -> FileResponse:
    return FileResponse(
        floor_service.picture_of(db, plan_id),
        media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/floor-plans/{plan_id}/state")
def map_state(plan_id: uuid.UUID, _: IncidentViewer, db: Db) -> MapStateOut:
    """Open incidents and recent events, each at its camera or at the area of its zone."""
    return floor_service.state(db, plan_id)


@router.get("/analytics/heatmaps")
def heatmap(
    _: Analyst,
    db: Db,
    camera_id: uuid.UUID,
    since: AwareDatetime,
    until: AwareDatetime,
    subject: Subject = "person",
    compare: bool = False,
) -> HeatmapOut:
    """Totals of movement at one camera. Single tracks cannot be read from them."""
    camera_service.get_camera(db, camera_id)
    return movement_service.heatmap(db, camera_id, since, until, subject, compare=compare)
