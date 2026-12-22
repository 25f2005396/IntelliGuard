"""Anonymous tracks. A track number is a temporary label, never an identity."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdMixin


class TrackingSession(IdMixin, Base):
    """One uninterrupted connection of a camera. Track numbers are unique within it."""

    __tablename__ = "tracking_sessions"

    camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), index=True
    )
    model: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None] = mapped_column(index=True)


class TrackedObject(IdMixin, Base):
    __tablename__ = "tracked_objects"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'lost', 'ended')", name="status"),
        Index("ix_tracked_objects_camera_id_first_seen_at", "camera_id", "first_seen_at"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tracking_sessions.id", ondelete="CASCADE"), index=True
    )
    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    track_number: Mapped[int]
    class_name: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(8))
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime] = mapped_column(index=True)
    best_confidence: Mapped[float]
    mean_confidence: Mapped[float]
    # How unusual the movement was, from 0 to 100. None without a baseline, -1 when the track says
    # too little to judge.
    anomaly_score: Mapped[float | None]
    # [seconds since first seen, x, y] of the point on the ground, as fractions of the picture.
    path: Mapped[list[Any]] = mapped_column(JSON)
