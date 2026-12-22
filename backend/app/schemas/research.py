"""Datasets, experiments, and what operators' judgements say about quality."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from app.schemas.common import ApiInput, ApiModel
from app.schemas.security import EventType
from app.vision.models import MODELS, POSE_MODELS

Folder = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,99}$")]
Kind = Literal["detection", "tracking", "movement"]
Split = Literal["val", "test"]


class DatasetIn(ApiInput):
    name: str = Field(min_length=1, max_length=80)
    folder: Folder
    description: str = Field("", max_length=2000)
    # Asked for, because many public datasets may be used for research only.
    license: str = Field(min_length=1, max_length=300)
    source: str = Field("", max_length=300)


class DatasetChange(ApiInput):
    description: str = Field("", max_length=2000)
    license: str = Field(min_length=1, max_length=300)
    source: str = Field("", max_length=300)


class DatasetOut(ApiModel):
    id: uuid.UUID
    name: str
    version: int
    folder: str
    kind: Kind | None
    description: str
    license: str
    source: str
    status: Literal["checking", "ready", "invalid", "failed"]
    error: str | None
    checksum: str
    statistics: dict[str, Any]
    problems: list[dict[str, str]]
    errors: int
    warnings: int
    author_label: str
    created_at: datetime
    progress: float | None = None


class FolderOut(ApiModel):
    name: str
    kind: Kind | None


class ExperimentIn(ApiInput):
    name: str = Field(min_length=1, max_length=120)
    dataset_id: uuid.UUID
    split: Split = "test"
    # Detection and tracking.
    model: str | None = None
    confidence: float = Field(0.35, ge=0.05, le=0.95)
    device: Literal["auto", "cuda", "cpu"] = "auto"
    # Tracking: every so many pictures, as if the camera were slower.
    frame_step: int = Field(1, ge=1, le=30)
    # Movement.
    approach: Literal["nearest", "isolation_forest"] = "nearest"
    allowed_rate: float = Field(0.01, ge=0.001, le=0.2)
    # Pictures, pictures of each video, or movements. 0 uses everything.
    limit: int = Field(0, ge=0, le=1_000_000)
    seed: int = Field(1, ge=0, le=2**31 - 1)

    @model_validator(mode="after")
    def _known_model(self) -> Self:
        if self.model is not None and self.model not in MODELS | POSE_MODELS:
            raise ValueError("This model is not known")
        return self


class ExperimentOut(ApiModel):
    id: uuid.UUID
    name: str
    kind: Kind
    dataset_id: uuid.UUID
    dataset_name: str
    dataset_version: int
    config: dict[str, Any]
    status: Literal["queued", "running", "done", "failed", "cancelled"]
    error: str | None
    metrics: dict[str, float | int | None]
    repeat_of: uuid.UUID | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    author_label: str
    progress: float | None = None


class ExperimentDetailOut(ExperimentOut):
    dataset_checksum: str
    rows: list[dict[str, Any]]
    curve: list[dict[str, float]]
    environment: dict[str, Any]
    # The first measurement with the same settings, when this one repeats it.
    differs: list[str] | None = None


class DeploymentOut(ApiModel):
    """A change of the model that cameras use. Taken from the audit log."""

    at: datetime
    by: str
    task: Literal["detection", "pose"]
    before: str
    after: str


class ModelUseOut(ApiModel):
    name: str
    task: Literal["detection", "pose", "faces"]
    description: str
    license: str
    sha256: str
    installed: bool
    in_use: bool
    experiments: int


class ModelsOut(ApiModel):
    models: list[ModelUseOut]
    deployments: list[DeploymentOut]


class QualityOut(ApiModel):
    """Judgements about one type of event."""

    event_type: EventType
    reported: int
    valid: int
    false_positive: int
    needs_review: int
    missed: int
    # Of the judged ones. None while nothing is judged.
    precision: float | None


class CalibrationOut(ApiModel):
    """What would have been reported if the detector had been required to be this sure."""

    confidence: float
    valid_kept: int
    false_kept: int


class FeedbackQualityOut(ApiModel):
    types: list[QualityOut]
    calibration: list[CalibrationOut]
    current_confidences: list[float]
