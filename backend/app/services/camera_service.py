"""Camera and group administration, and starting and stopping capture."""

import time
import uuid
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.config import get_settings
from app.core.errors import Conflict, Invalid, NotFound
from app.core.permissions import Perm
from app.models import Camera, CameraGroup, Video
from app.schemas.camera import (
    CameraCreateIn,
    CameraOut,
    CameraUpdateIn,
    DetectionOptions,
    NetworkSource,
    SourceIn,
    VideoSource,
    WebcamSource,
)
from app.schemas.common import PageParams
from app.services import audit_service, rule_service, video_service
from app.services.context import Actor
from app.services.vision_supervisor import VisionSupervisor
from app.vision.classes import CLASSES

SCHEMES = ("rtsp", "rtsps", "http", "https")


def parse_network_source(data: NetworkSource) -> tuple[dict[str, str], str, bool]:
    """Return the parts to encrypt, a label that is safe to show, and whether it has a login."""
    try:
        parts = urlsplit(data.url)
        host, port = parts.hostname, parts.port
    except ValueError as error:
        raise Invalid("This is not a valid address.", details={"field": "url"}) from error
    if parts.scheme.lower() not in SCHEMES or not host:
        raise Invalid(
            "Use an address that starts with rtsp://, rtsps://, http:// or https://.",
            details={"field": "url"},
        )
    if any(c.isspace() or ord(c) < 32 for c in data.url):
        raise Invalid("The address must not contain spaces.", details={"field": "url"})
    username = data.username or unquote(parts.username or "")
    password = data.password or unquote(parts.password or "")
    address = f"[{host}]" if ":" in host else host
    if port:
        address = f"{address}:{port}"
    scheme = parts.scheme.lower()
    clean = urlunsplit((scheme, address, parts.path, parts.query, ""))
    secret = {"url": clean, "username": username, "password": password}
    # Paths and queries are left out of the label, because some cameras put passwords there.
    return secret, f"{scheme}://{address}", bool(username or password)


def network_url(secret: dict[str, str]) -> str:
    if not (secret["username"] or secret["password"]):
        return secret["url"]
    login = f"{quote(secret['username'], safe='')}:{quote(secret['password'], safe='')}@"
    return secret["url"].replace("://", f"://{login}", 1)


def vision_source(camera: Camera) -> dict[str, Any] | None:
    """The source as the vision process needs it. None if its credentials cannot be decrypted."""
    if camera.source_type == "webcam":
        return {"kind": "webcam", "index": camera.webcam_index}
    if camera.source_type == "video":
        path = str(video_service.path_of(camera.video)) if camera.video else ""
        return {"kind": "video", "path": path, "loop": camera.loop_video}
    secret = crypto.decrypt(camera.encrypted_source or "")
    return {"kind": "network", "url": network_url(secret)} if secret else None


def to_out(camera: Camera, actor: Actor, supervisor: VisionSupervisor) -> CameraOut:
    hidden = set()
    if Perm.CAMERAS_MANAGE not in actor.permissions:
        hidden = {"source_label", "has_credentials", "webcam_index", "video", "loop_video"}
    fields = {
        name: getattr(camera, name)
        for name in CameraOut.model_fields
        if name not in ("live", "detection") and name not in hidden
    }
    return CameraOut.model_validate(
        {
            **fields,
            "detection": _detection_options(camera),
            "live": supervisor.status_of(str(camera.id)),
        }
    )


def _detection_options(camera: Camera) -> DetectionOptions:
    return DetectionOptions(
        enabled=camera.detection_enabled,
        fps=camera.detection_fps,
        confidence=camera.detection_confidence,
        classes=camera.detection_classes,
        pose=camera.pose_enabled,
        faces=camera.faces_enabled,
    )


def list_cameras(
    db: Session,
    params: PageParams,
    *,
    search: str | None = None,
    group_id: uuid.UUID | None = None,
) -> tuple[list[Camera], int]:
    conditions = []
    if search:
        conditions.append(
            Camera.name.icontains(search, autoescape=True)
            | Camera.location.icontains(search, autoescape=True)
        )
    if group_id:
        conditions.append(Camera.group_id == group_id)
    total = db.scalar(select(func.count(Camera.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(Camera)
        .where(*conditions)
        .order_by(Camera.name)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total


def get_camera(db: Session, camera_id: uuid.UUID) -> Camera:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise NotFound("Camera not found.")
    return camera


def create_camera(db: Session, actor: Actor, data: CameraCreateIn) -> Camera:
    camera = Camera()
    _apply_details(db, camera, data)
    _apply_source(db, camera, data.source)
    db.add(camera)
    db.flush()
    audit_service.record_by(db, actor, "cameras.create", _target(camera), source=camera.source_type)
    db.commit()
    return camera


def update_camera(
    db: Session,
    actor: Actor,
    supervisor: VisionSupervisor,
    camera_id: uuid.UUID,
    data: CameraUpdateIn,
) -> Camera:
    camera = get_camera(db, camera_id)
    old_video = camera.video_id
    before = _snapshot(camera)
    _apply_details(db, camera, data)
    if data.source:
        _apply_source(db, camera, data.source)
    after = _snapshot(camera)
    changes = {k: {"from": before[k], "to": after[k]} for k in after if before[k] != after[k]}
    if data.source and "source" not in changes:
        changes["source"] = "replaced"
    audit_service.record_by(db, actor, "cameras.update", _target(camera), **changes)
    db.commit()
    if camera.is_enabled:
        _start(camera, supervisor)
    if old_video and old_video != camera.video_id:
        video_service.remove_unused(db, old_video)
    return camera


def delete_camera(
    db: Session, actor: Actor, supervisor: VisionSupervisor, camera_id: uuid.UUID
) -> None:
    camera = get_camera(db, camera_id)
    video_id = camera.video_id
    was_running = camera.is_enabled
    audit_service.record_by(db, actor, "cameras.delete", _target(camera))
    db.delete(camera)
    db.commit()
    supervisor.stop_camera(str(camera_id))
    if video_id:
        if was_running:
            time.sleep(0.5)  # Lets the vision process close the file, which Windows requires.
        video_service.remove_unused(db, video_id)


def connect(
    db: Session, actor: Actor, supervisor: VisionSupervisor, camera_id: uuid.UUID
) -> Camera:
    camera = get_camera(db, camera_id)
    limit = get_settings().max_active_cameras
    if not camera.is_enabled:
        active = db.scalar(select(func.count(Camera.id)).where(Camera.is_enabled)) or 0
        if active >= limit:
            raise Conflict(f"At most {limit} cameras can run at once. Stop another one first.")
        camera.is_enabled = True
        audit_service.record_by(db, actor, "cameras.connect", _target(camera))
        db.commit()
    _start(camera, supervisor)
    return camera


def disconnect(
    db: Session, actor: Actor, supervisor: VisionSupervisor, camera_id: uuid.UUID
) -> Camera:
    camera = get_camera(db, camera_id)
    if camera.is_enabled:
        camera.is_enabled = False
        audit_service.record_by(db, actor, "cameras.disconnect", _target(camera))
        db.commit()
    supervisor.stop_camera(str(camera.id))
    return camera


def set_all(db: Session, actor: Actor, supervisor: VisionSupervisor, enabled: bool) -> int:
    """Start or stop every camera. Starting stops at the configured limit."""
    cameras = db.scalars(
        select(Camera).where(Camera.is_enabled != enabled).order_by(Camera.name)
    ).all()
    if enabled:
        active = db.scalar(select(func.count(Camera.id)).where(Camera.is_enabled)) or 0
        cameras = cameras[: max(0, get_settings().max_active_cameras - active)]
    for camera in cameras:
        (connect if enabled else disconnect)(db, actor, supervisor, camera.id)
    return len(cameras)


def resume_enabled(db: Session, supervisor: VisionSupervisor) -> None:
    """Start the cameras that were running before the API restarted."""
    for camera in db.scalars(select(Camera).where(Camera.is_enabled)):
        _start(camera, supervisor)


def source_for_test(
    db: Session, source: SourceIn | None, camera_id: uuid.UUID | None
) -> dict[str, Any]:
    if (source is None) == (camera_id is None):
        raise Invalid("Provide either a source or a camera.")
    if camera_id:
        camera = get_camera(db, camera_id)
    else:
        camera = Camera()
        _fill_source(db, camera, source)
    result = vision_source(camera)
    if result is None:
        raise Conflict(
            "The saved credentials can no longer be read. Enter the camera source again.",
            code="credentials_unreadable",
        )
    return result


def list_groups(db: Session) -> list[CameraGroup]:
    return list(db.scalars(select(CameraGroup).order_by(CameraGroup.name)))


def save_group(
    db: Session, actor: Actor, name: str, group_id: uuid.UUID | None = None
) -> CameraGroup:
    group = _get_group(db, group_id) if group_id else CameraGroup()
    if db.scalar(
        select(CameraGroup.id).where(CameraGroup.name == name, CameraGroup.id != group_id)
    ):
        raise Conflict("A group with that name already exists.", details={"field": "name"})
    group.name = name
    db.add(group)
    db.flush()
    action = "camera_groups.update" if group_id else "camera_groups.create"
    audit_service.record_by(db, actor, action, ("camera_group", group.id, name))
    db.commit()
    return group


def delete_group(db: Session, actor: Actor, group_id: uuid.UUID) -> None:
    group = _get_group(db, group_id)
    audit_service.record_by(
        db, actor, "camera_groups.delete", ("camera_group", group.id, group.name)
    )
    db.delete(group)
    db.commit()


def _start(camera: Camera, supervisor: VisionSupervisor) -> None:
    source = vision_source(camera)
    if source is None:
        supervisor.set_failed(str(camera.id), "credentials_unreadable")
        return
    options = _detection_options(camera)
    supervisor.start_camera(
        str(camera.id),
        source,
        max_width=camera.max_width,
        target_fps=camera.target_fps,
        detection=options.model_dump(include={"fps", "confidence", "classes"})
        if options.enabled
        else None,
    )


def _apply_details(db: Session, camera: Camera, data: CameraCreateIn) -> None:
    clash = select(Camera.id).where(Camera.name == data.name)
    if camera.id:
        clash = clash.where(Camera.id != camera.id)
    with db.no_autoflush:
        if db.scalar(clash):
            raise Conflict("A camera with that name already exists.", details={"field": "name"})
        camera.group = _get_group(db, data.group_id) if data.group_id else None
    camera.name = data.name
    camera.location = data.location
    camera.max_width = data.max_width
    camera.target_fps = data.target_fps
    camera.schedule_id = (
        rule_service.require_schedule(db, data.schedule_id).id if data.schedule_id else None
    )
    camera.detection_enabled = data.detection.enabled
    camera.detection_fps = data.detection.fps
    camera.detection_confidence = data.detection.confidence
    camera.pose_enabled = data.detection.pose
    camera.faces_enabled = data.detection.faces
    camera.detection_classes = sorted(set(data.detection.classes), key=list(CLASSES).index)


def _apply_source(db: Session, camera: Camera, source: SourceIn) -> None:
    with db.no_autoflush:
        if isinstance(source, WebcamSource):
            clash = select(Camera.name).where(Camera.webcam_index == source.index)
        elif isinstance(source, VideoSource):
            clash = select(Camera.name).where(Camera.video_id == source.video_id)
        else:
            clash = None
        if clash is not None:
            if camera.id:
                clash = clash.where(Camera.id != camera.id)
            if name := db.scalar(clash):
                field = "index" if isinstance(source, WebcamSource) else "video_id"
                raise Conflict(f"Already used by the camera {name}.", details={"field": field})
        _fill_source(db, camera, source)


def _fill_source(db: Session, camera: Camera, source: SourceIn | None) -> None:
    camera.webcam_index = camera.encrypted_source = camera.source_label = camera.video = None
    camera.has_credentials = False
    camera.loop_video = True
    if isinstance(source, WebcamSource):
        camera.source_type = "webcam"
        camera.webcam_index = source.index
    elif isinstance(source, NetworkSource):
        secret, label, has_login = parse_network_source(source)
        camera.source_type = "network"
        camera.encrypted_source = crypto.encrypt(secret)
        camera.source_label = label
        camera.has_credentials = has_login
    elif isinstance(source, VideoSource):
        video = db.get(Video, source.video_id)
        if video is None:
            raise Invalid("Upload the video again.", details={"field": "video_id"})
        camera.source_type = "video"
        camera.video = video
        camera.loop_video = source.loop


def _snapshot(camera: Camera) -> dict[str, Any]:
    return {
        "name": camera.name,
        "location": camera.location,
        "group": camera.group.name if camera.group else None,
        "max_width": camera.max_width,
        "target_fps": camera.target_fps,
        "detection": camera.detection_enabled,
        "detection_fps": camera.detection_fps,
        "detection_confidence": camera.detection_confidence,
        "detection_classes": ", ".join(camera.detection_classes),
        "pose": camera.pose_enabled,
        "faces": camera.faces_enabled,
        "schedule": str(camera.schedule_id) if camera.schedule_id else None,
        "source": camera.source_label or camera.source_type,
    }


def _get_group(db: Session, group_id: uuid.UUID) -> CameraGroup:
    group = db.get(CameraGroup, group_id)
    if group is None:
        raise NotFound("Camera group not found.")
    return group


def _target(camera: Camera) -> tuple[str, object, str]:
    return ("camera", camera.id, camera.name)


def count_cameras(db: Session) -> tuple[int, int]:
    """Return how many cameras exist and how many are switched on."""
    total = db.scalar(select(func.count(Camera.id))) or 0
    enabled = db.scalar(select(func.count(Camera.id)).where(Camera.is_enabled)) or 0
    return total, enabled
