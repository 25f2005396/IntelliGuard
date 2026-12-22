import base64
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from starlette.concurrency import run_in_threadpool

from app.api.deps import AppRuntime, Db, Paging, requires
from app.core.permissions import Perm
from app.schemas.camera import (
    BulkResultOut,
    CameraCreateIn,
    CameraOut,
    CameraUpdateIn,
    ClassName,
    FinishUploadIn,
    GroupIn,
    GroupOut,
    HealthOut,
    SurveillanceStatusOut,
    TestResultOut,
    TestSourceIn,
    TrackOut,
    UploadOut,
    VideoOut,
)
from app.schemas.common import Page
from app.services import camera_service, health_service, tracking_service, video_service
from app.services.context import Actor

router = APIRouter(tags=["cameras"])
MAX_PIECE = 8 * 1024 * 1024
Viewer = Annotated[Actor, Depends(requires(Perm.CAMERAS_VIEW))]
Controller = Annotated[Actor, Depends(requires(Perm.CAMERAS_CONTROL))]
Manager = Annotated[Actor, Depends(requires(Perm.CAMERAS_MANAGE))]


@router.get("/cameras")
def list_cameras(
    actor: Viewer,
    db: Db,
    runtime: AppRuntime,
    paging: Paging,
    search: Annotated[str | None, Query(max_length=100)] = None,
    group_id: uuid.UUID | None = None,
) -> Page[CameraOut]:
    cameras, total = camera_service.list_cameras(db, paging, search=search, group_id=group_id)
    return Page(
        items=[camera_service.to_out(c, actor, runtime.supervisor) for c in cameras],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/cameras", status_code=201)
def create_camera(data: CameraCreateIn, actor: Manager, db: Db, runtime: AppRuntime) -> CameraOut:
    camera = camera_service.create_camera(db, actor, data)
    return camera_service.to_out(camera, actor, runtime.supervisor)


@router.post("/cameras/test")
def test_source(data: TestSourceIn, _: Manager, db: Db, runtime: AppRuntime) -> TestResultOut:
    source = camera_service.source_for_test(db, data.source, data.camera_id)
    db.close()  # A test can take many seconds; do not hold a connection meanwhile.
    result, jpeg = runtime.supervisor.probe(source)
    image = f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode()}" if jpeg else None
    result.pop("request_id", None)
    return TestResultOut(**result, image=image)


@router.post("/videos/uploads", status_code=201)
def begin_upload(_: Manager) -> UploadOut:
    return UploadOut(upload_id=video_service.begin_upload(), size=0)


@router.put("/videos/uploads/{upload_id}")
async def upload_piece(
    upload_id: uuid.UUID, offset: Annotated[int, Query(ge=0)], request: Request, _: Manager
) -> UploadOut:
    """The request body is the next piece of the file, as raw bytes."""
    piece = bytearray()
    async for chunk in request.stream():
        piece += chunk
        if len(piece) > MAX_PIECE:
            raise video_service.TooLarge("Send at most 8 MB at a time.")
    size = await run_in_threadpool(video_service.append, upload_id, offset, bytes(piece))
    return UploadOut(upload_id=upload_id, size=size)


@router.post("/videos", status_code=201)
def finish_upload(data: FinishUploadIn, actor: Manager, db: Db, runtime: AppRuntime) -> VideoOut:
    """Check an uploaded file and make it available as a camera source."""
    video = video_service.finish_upload(
        db, actor, runtime.supervisor, data.upload_id, data.filename
    )
    return VideoOut.model_validate(video)


@router.get("/cameras/{camera_id}")
def get_camera(camera_id: uuid.UUID, actor: Viewer, db: Db, runtime: AppRuntime) -> CameraOut:
    return camera_service.to_out(
        camera_service.get_camera(db, camera_id), actor, runtime.supervisor
    )


@router.put("/cameras/{camera_id}")
def update_camera(
    camera_id: uuid.UUID, data: CameraUpdateIn, actor: Manager, db: Db, runtime: AppRuntime
) -> CameraOut:
    camera = camera_service.update_camera(db, actor, runtime.supervisor, camera_id, data)
    runtime.security.reload()
    return camera_service.to_out(camera, actor, runtime.supervisor)


@router.delete("/cameras/{camera_id}", status_code=204)
def delete_camera(camera_id: uuid.UUID, actor: Manager, db: Db, runtime: AppRuntime) -> None:
    camera_service.delete_camera(db, actor, runtime.supervisor, camera_id)
    runtime.security.reload()


@router.post("/cameras/{camera_id}/connect")
def connect(camera_id: uuid.UUID, actor: Controller, db: Db, runtime: AppRuntime) -> CameraOut:
    camera = camera_service.connect(db, actor, runtime.supervisor, camera_id)
    return camera_service.to_out(camera, actor, runtime.supervisor)


@router.post("/cameras/{camera_id}/disconnect")
def disconnect(camera_id: uuid.UUID, actor: Controller, db: Db, runtime: AppRuntime) -> CameraOut:
    camera = camera_service.disconnect(db, actor, runtime.supervisor, camera_id)
    return camera_service.to_out(camera, actor, runtime.supervisor)


@router.get("/cameras/{camera_id}/history")
def history(camera_id: uuid.UUID, _: Viewer, db: Db, paging: Paging) -> Page[HealthOut]:
    camera_service.get_camera(db, camera_id)
    rows, total = health_service.connection_history(db, camera_id, paging)
    return Page(
        items=[HealthOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/cameras/{camera_id}/tracks")
def tracks(
    camera_id: uuid.UUID, _: Viewer, db: Db, paging: Paging, class_name: ClassName | None = None
) -> Page[TrackOut]:
    """What was seen, newest first. Track numbers are temporary labels, not identities."""
    camera_service.get_camera(db, camera_id)
    rows, total = tracking_service.list_tracks(db, camera_id, paging, class_name=class_name)
    return Page(
        items=[TrackOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/camera-groups")
def list_groups(_: Viewer, db: Db) -> list[GroupOut]:
    return [GroupOut.model_validate(g) for g in camera_service.list_groups(db)]


@router.post("/camera-groups", status_code=201)
def create_group(data: GroupIn, actor: Manager, db: Db) -> GroupOut:
    return GroupOut.model_validate(camera_service.save_group(db, actor, data.name))


@router.put("/camera-groups/{group_id}")
def rename_group(group_id: uuid.UUID, data: GroupIn, actor: Manager, db: Db) -> GroupOut:
    return GroupOut.model_validate(camera_service.save_group(db, actor, data.name, group_id))


@router.delete("/camera-groups/{group_id}", status_code=204)
def delete_group(group_id: uuid.UUID, actor: Manager, db: Db) -> None:
    camera_service.delete_group(db, actor, group_id)


@router.get("/surveillance/status")
def surveillance_status(_: Viewer, db: Db, runtime: AppRuntime) -> SurveillanceStatusOut:
    total, enabled = camera_service.count_cameras(db)
    statuses = runtime.supervisor.statuses()
    return SurveillanceStatusOut(
        total=total,
        enabled=enabled,
        online=sum(s.status == "online" for s in statuses),
        cameras=statuses,
    )


@router.post("/surveillance/start")
def start_all(actor: Controller, db: Db, runtime: AppRuntime) -> BulkResultOut:
    return BulkResultOut(changed=camera_service.set_all(db, actor, runtime.supervisor, True))


@router.post("/surveillance/stop")
def stop_all(actor: Controller, db: Db, runtime: AppRuntime) -> BulkResultOut:
    return BulkResultOut(changed=camera_service.set_all(db, actor, runtime.supervisor, False))
