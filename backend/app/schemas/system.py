import uuid
from datetime import datetime
from typing import Annotated, Any, Literal
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, Field

from app.schemas.camera import DetectorStatus
from app.schemas.common import ApiInput, ApiModel
from app.schemas.security import EventType, Severity
from app.vision.models import DEFAULT_MODEL, DEFAULT_POSE_MODEL, MODELS, POSE_MODELS


def _known_timezone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("Unknown timezone; use an IANA name such as Asia/Kolkata")
    return value


def _known_model(value: str) -> str:
    if value not in MODELS:
        raise ValueError("Unknown detection model")
    return value


def _known_pose_model(value: str) -> str:
    if value not in POSE_MODELS:
        raise ValueError("Unknown pose model")
    return value


class ModelOut(BaseModel):
    task: Literal["detection", "pose", "faces"]
    name: str
    description: str
    license: str
    installed: bool


class SettingsOut(BaseModel):
    organization_name: str
    timezone: str
    detection_model: str = DEFAULT_MODEL
    pose_model: str = DEFAULT_POSE_MODEL
    # Seconds of video before and after an event.
    evidence_before_seconds: int = 5
    evidence_after_seconds: int = 5
    # Events on one camera this close together belong to one incident.
    incident_window_seconds: int = 120
    # The same rule and object again within this time is only a repeat.
    repeat_window_seconds: int = 60
    # Points added to the priority of each type of event.
    type_weights: dict[EventType, int] = {}
    # A camera that is unreachable this long is an event.
    offline_after_seconds: int = 30
    offline_severity: Severity = "low"
    # Off by default. Only enrolled people who agreed are ever recognised.
    face_recognition: bool = False
    # Similarity from which a face may be an enrolled person. Higher means fewer mistakes.
    face_threshold: float = 0.45


class SettingsIn(ApiInput):
    organization_name: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    timezone: Annotated[str, AfterValidator(_known_timezone)] | None = None
    detection_model: Annotated[str, AfterValidator(_known_model)] | None = None
    evidence_before_seconds: Annotated[int, Field(ge=0, le=15)] | None = None
    evidence_after_seconds: Annotated[int, Field(ge=1, le=30)] | None = None
    incident_window_seconds: Annotated[int, Field(ge=10, le=3600)] | None = None
    repeat_window_seconds: Annotated[int, Field(ge=0, le=3600)] | None = None
    type_weights: dict[EventType, Annotated[int, Field(ge=-40, le=40)]] | None = None
    offline_after_seconds: Annotated[int, Field(ge=10, le=3600)] | None = None
    offline_severity: Severity | None = None
    pose_model: Annotated[str, AfterValidator(_known_pose_model)] | None = None
    face_recognition: bool | None = None
    face_threshold: Annotated[float, Field(ge=0.35, le=0.9)] | None = None


class AuditOut(ApiModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    outcome: Literal["success", "failure"]
    actor_label: str | None
    target_type: str | None
    target_id: str | None
    target_label: str | None
    details: dict[str, Any]
    request_id: str | None
    ip_address: str | None


class GpuOut(BaseModel):
    name: str
    utilization_percent: int
    memory_used_bytes: int
    memory_total_bytes: int
    temperature_c: int


class VisionOut(BaseModel):
    state: Literal["idle", "running", "restarting"]
    restarts: int
    memory_bytes: int | None
    active_cameras: int
    detector: DetectorStatus
    video_viewers: int
    live_connections: int


class SystemStatusOut(BaseModel):
    version: str
    environment: str
    started_at: datetime
    checked_at: datetime
    database_engine: str
    database_latency_ms: float
    cpu_percent: float
    cpu_count: int
    memory_used_bytes: int
    memory_total_bytes: int
    process_memory_bytes: int
    storage_used_bytes: int
    storage_total_bytes: int
    gpus: list[GpuOut]
    vision: VisionOut
    active_users: int
    active_sessions: int
