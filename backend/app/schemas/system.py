import uuid
from datetime import datetime
from typing import Annotated, Any, Literal
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, Field

from app.schemas.common import ApiInput, ApiModel


def _known_timezone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("Unknown timezone; use an IANA name such as Asia/Kolkata")
    return value


class SettingsOut(BaseModel):
    organization_name: str
    timezone: str


class SettingsIn(ApiInput):
    organization_name: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    timezone: Annotated[str, AfterValidator(_known_timezone)] | None = None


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
