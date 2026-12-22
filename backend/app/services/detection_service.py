"""Which models are used, and which cameras need more than detection."""

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict
from app.models import ActivityRule, Camera, CameraLink
from app.rules.behaviour import NEEDS_POSE
from app.schemas.system import ModelOut
from app.services import settings_service
from app.vision.models import (
    ALL_MODELS,
    FACE_DETECTOR,
    FACE_RECOGNIZER,
    MODELS,
    POSE_MODELS,
    ModelInfo,
)


def list_models() -> list[ModelOut]:
    return [
        ModelOut(
            task=_task(m),
            name=m.name,
            description=m.description,
            license=m.license,
            installed=_is_installed(m),
        )
        for m in ALL_MODELS.values()
    ]


def _task(model: ModelInfo) -> Literal["detection", "pose", "faces"]:
    if model.name in MODELS:
        return "detection"
    return "pose" if model.name in POSE_MODELS else "faces"


def _is_installed(model: ModelInfo) -> bool:
    return (get_settings().models_dir / model.filename).is_file()


def require_installed(name: str, field: str = "detection_model") -> None:
    if not _is_installed(ALL_MODELS[name]):
        raise Conflict(
            f"The model {name} is not installed on this server.", details={"field": field}
        )


def require_face_models() -> None:
    for model in (FACE_DETECTOR, FACE_RECOGNIZER):
        require_installed(model.name, "face_recognition")


def detector_config(db: Session) -> dict[str, Any]:
    """What the vision process needs to load the chosen models."""
    settings, chosen = get_settings(), settings_service.get_all(db)
    model, pose = MODELS[chosen.detection_model], POSE_MODELS[chosen.pose_model]
    return {
        "model": model.name,
        "path": str(settings.models_dir / model.filename),
        "sha256": model.sha256,
        "device": settings.detection_device,
        "pose": {
            "model": pose.name,
            "path": str(settings.models_dir / pose.filename),
            "sha256": pose.sha256,
        },
    }


def analyst_config(db: Session) -> dict[str, Any]:
    """Which cameras need body joints, clothing colours or faces. Nothing more is computed."""
    rules = select(ActivityRule.camera_id).where(
        ActivityRule.is_enabled, ActivityRule.kind.in_(NEEDS_POSE)
    )
    pose = select(Camera.id).where(Camera.pose_enabled | Camera.id.in_(rules))
    linked = {
        i
        for row in db.execute(select(CameraLink.from_camera_id, CameraLink.to_camera_id))
        for i in row
    }
    faces = (
        db.scalars(select(Camera.id).where(Camera.faces_enabled)).all()
        if settings_service.get_all(db).face_recognition
        else []
    )
    return {
        "pose": sorted(str(i) for i in db.scalars(pose)),
        "appearance": sorted(str(i) for i in linked),
        "faces": sorted(str(i) for i in faces),
        "models_dir": str(get_settings().models_dir),
    }
