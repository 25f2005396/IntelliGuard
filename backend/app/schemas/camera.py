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
    detection_fps: float | None = None
    # From capturing a picture to knowing what is in it.
    detection_delay_ms: float | None = None


class DetectorStatus(BaseModel):
    """The detector is shared by all cameras."""

    state: Literal["idle", "loading", "ready", "failed"] = "idle"
    error: str | None = None
    model: str | None = None
    device: str | None = None
    frames_per_second: float | None = None
    skipped_per_second: float | None = None
    batch_size: float | None = None
    inference_ms: float | None = None
    busy_percent: int | None = None
    # Whether the model for body joints is loaded, and what is wrong with it.
    pose: bool = False
    pose_error: str | None = None


ClassName = Literal[
    "person",
    "bicycle",
    "car",
    "motorcycle",
    "bus",
    "truck",
    "backpack",
    "handbag",
    "suitcase",
    "laptop",
    "phone",
]


class DetectionOptions(ApiInput):
    enabled: bool = True
    fps: int = Field(10, ge=1, le=30)
    # Not lower than 0.15, because weaker detections are used only to continue a track.
    confidence: float = Field(0.4, ge=0.15, le=0.95)
    classes: list[ClassName] = Field(default=["person"], min_length=1, max_length=11)
    # Estimate body joints, to show what people are doing.
    pose: bool = False
    # Look for enrolled people. Needs face recognition to be on in System Settings.
    faces: bool = False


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
    detection: DetectionOptions = DetectionOptions()
    # When the rules of this camera apply. None means always.
    schedule_id: uuid.UUID | None = None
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
    detection: DetectionOptions
    schedule_id: uuid.UUID | None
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


class TrackOut(ApiModel):
    id: uuid.UUID
    session_id: uuid.UUID
    track_number: int
    class_name: str
    status: Literal["active", "lost", "ended"]
    first_seen_at: datetime
    last_seen_at: datetime
    best_confidence: float
    mean_confidence: float
    path: list[tuple[float, float, float]]


class SurveillanceStatusOut(BaseModel):
    total: int
    enabled: int
    online: int
    cameras: list[CameraStatus]


class BulkResultOut(BaseModel):
    changed: int
