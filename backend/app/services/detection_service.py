"""Which detection model is used."""

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict
from app.schemas.system import ModelOut
from app.services import settings_service
from app.vision.models import LICENSE, MODELS


def list_models() -> list[ModelOut]:
    folder = get_settings().models_dir
    return [
        ModelOut(
            name=m.name,
            description=m.description,
            license=LICENSE,
            installed=(folder / m.filename).is_file(),
        )
        for m in MODELS.values()
    ]


def require_installed(name: str) -> None:
    if not (get_settings().models_dir / MODELS[name].filename).is_file():
        raise Conflict(
            f"The model {name} is not installed on this server.",
            details={"field": "detection_model"},
        )


def detector_config(db: Session) -> dict[str, Any]:
    """What the vision process needs to load the chosen model."""
    settings = get_settings()
    model = MODELS[settings_service.get_all(db).detection_model]
    return {
        "model": model.name,
        "path": str(settings.models_dir / model.filename),
        "sha256": model.sha256,
        "device": settings.detection_device,
    }
