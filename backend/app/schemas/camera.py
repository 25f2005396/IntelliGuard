import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.common import ApiInput, ApiModel

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
State = Literal["stopped", "connecting", "online", "reconnecting", "ended"]


class CameraStatus(BaseModel):
    """Live state, reported by the vision process."""

    camera_id: str
    status: State = "stopped"
    error: str | None = None
    width: int | None = None
    height: int | None = None
    captured_fps: float | None = None
    processed_fps: float | None = None
    latency_ms: float | None = None


class WebcamSource(ApiInput):
    kind: Literal["webcam"]
    index: int = Field(ge=0, le=15)


class NetworkSource(ApiInput):
    kind: Literal["network"]
    url: str = Field(min_length=8, max_length=2000)
    username: str | None = Field(None, max_length=200)
    password: str | None = Field(None, max_length=200)


class VideoSource(ApiInput):
    kind: Literal["video"]
    video_id: uuid.UUID
    loop: bool = True


SourceIn = Annotated[WebcamSource | NetworkSource | VideoSource, Field(discriminator="kind")]


class CameraCreateIn(ApiInput):
    name: Name
    location: str = Field("", max_length=120)
    group_id: uuid.UUID | None = None
    max_width: Literal[640, 960, 1280, 1920] = 1280
    target_fps: int = Field(10, ge=1, le=30)
    source: SourceIn


class CameraUpdateIn(CameraCreateIn):
    # Left out to keep the current source, because its credentials are never sent out for editing.
    source: SourceIn | None = None  # type: ignore[assignment]


class TestSourceIn(ApiInput):
    """Test a new source, or the saved source of an existing camera."""

    source: SourceIn | None = None
    camera_id: uuid.UUID | None = None


class TestResultOut(BaseModel):
    ok: bool
    error: str | None = None
    width: int | None = None
    height: int | None = None
    image: str | None = Field(None, description="JPEG preview as a data URL")


class GroupIn(ApiInput):
    name: Name


class GroupOut(ApiModel):
    id: uuid.UUID
    name: str


class UploadOut(BaseModel):
    upload_id: uuid.UUID
    size: int


class FinishUploadIn(ApiInput):
    upload_id: uuid.UUID
    filename: str = Field(min_length=1, max_length=255)


class VideoOut(ApiModel):
    id: uuid.UUID
    original_name: str
    size_bytes: int
    width: int
    height: int


class CameraOut(ApiModel):
    id: uuid.UUID
    name: str
    location: str
    group: GroupOut | None
    source_type: Literal["webcam", "network", "video"]
    # The fields down to loop_video are filled in only for people who can manage cameras.
    source_label: str | None = None
    has_credentials: bool | None = None
    webcam_index: int | None = None
    video: VideoOut | None = None
    loop_video: bool | None = None
    max_width: int
    target_fps: int
    is_enabled: bool
    last_connected_at: datetime | None
    live: CameraStatus


class HealthOut(ApiModel):
    observed_at: datetime
    status: State
    error: str | None
    captured_fps: float | None
    processed_fps: float | None
    latency_ms: float | None


class SurveillanceStatusOut(BaseModel):
    total: int
    enabled: int
    online: int
    cameras: list[CameraStatus]


class BulkResultOut(BaseModel):
    changed: int
