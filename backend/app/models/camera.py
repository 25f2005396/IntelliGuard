"""Cameras, their groups, uploaded videos and health history."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, BigInteger, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin, utcnow


class CameraGroup(IdMixin, TimestampMixin, Base):
    __tablename__ = "camera_groups"

    name: Mapped[str] = mapped_column(String(80), unique=True)


class Video(IdMixin, TimestampMixin, Base):
    """Metadata of an uploaded file. The file itself is in the storage folder."""

    __tablename__ = "videos"

    original_name: Mapped[str] = mapped_column(String(200))
    storage_key: Mapped[str] = mapped_column(String(120), unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    width: Mapped[int]
    height: Mapped[int]
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class Camera(IdMixin, TimestampMixin, Base):
    __tablename__ = "cameras"
    __table_args__ = (
        CheckConstraint("source_type IN ('webcam', 'network', 'video')", name="source_type"),
        CheckConstraint("target_fps BETWEEN 1 AND 30", name="target_fps"),
    )

    name: Mapped[str] = mapped_column(String(80), unique=True)
    location: Mapped[str] = mapped_column(String(120), default="")
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("camera_groups.id", ondelete="SET NULL"), index=True
    )
    source_type: Mapped[str] = mapped_column(String(16))
    webcam_index: Mapped[int | None]
    # The full address with credentials, encrypted. Never sent to clients.
    encrypted_source: Mapped[str | None] = mapped_column(Text)
    # Scheme, host and port only, safe to show.
    source_label: Mapped[str | None] = mapped_column(String(300))
    has_credentials: Mapped[bool] = mapped_column(default=False)
    video_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("videos.id", ondelete="RESTRICT"), unique=True
    )
    loop_video: Mapped[bool] = mapped_column(default=True)
    max_width: Mapped[int] = mapped_column(default=1280)
    target_fps: Mapped[int] = mapped_column(default=10)
    detection_enabled: Mapped[bool] = mapped_column(default=True)
    detection_fps: Mapped[int] = mapped_column(default=10)
    detection_confidence: Mapped[float] = mapped_column(default=0.4)
    detection_classes: Mapped[list[str]] = mapped_column(JSON)
    # Body joints, for activities. Rules that need them switch this on by themselves.
    pose_enabled: Mapped[bool] = mapped_column(default=False)
    # Compare faces with enrolled people, if face recognition is on in System Settings.
    faces_enabled: Mapped[bool] = mapped_column(default=False)
    # Applies to rules of this camera that have no schedule of their own. None means always.
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("schedules.id", ondelete="RESTRICT"), index=True
    )
    # What the operator asked for. The live state comes from the vision process.
    is_enabled: Mapped[bool] = mapped_column(default=False)
    last_connected_at: Mapped[datetime | None]

    group: Mapped[CameraGroup | None] = relationship(lazy="joined")
    video: Mapped[Video | None] = relationship(lazy="joined")


class CameraHealth(IdMixin, Base):
    """A row for each status change, plus a sample a minute while a camera is on."""

    __tablename__ = "camera_health"
    __table_args__ = (Index("ix_camera_health_camera_id_observed_at", "camera_id", "observed_at"),)

    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    observed_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(String(40))
    is_transition: Mapped[bool]
    captured_fps: Mapped[float | None]
    processed_fps: Mapped[float | None]
    latency_ms: Mapped[float | None]
