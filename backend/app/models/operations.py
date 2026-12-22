"""History of the health of this installation."""

from datetime import datetime

from sqlalchemy import BigInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdMixin, utcnow


class SystemSample(IdMixin, Base):
    """One reading a minute. Empty when a sensor is missing or nothing happened."""

    __tablename__ = "system_samples"

    observed_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    cpu_percent: Mapped[float]
    memory_percent: Mapped[float]
    storage_percent: Mapped[float]
    gpu_percent: Mapped[float | None]
    gpu_memory_percent: Mapped[float | None]
    database_ms: Mapped[float]
    cameras_enabled: Mapped[int]
    cameras_online: Mapped[int]
    analysed_fps: Mapped[float | None]
    skipped_fps: Mapped[float | None]
    inference_ms: Mapped[float | None]
    queued: Mapped[int]
    connections: Mapped[int]
    request_p95_ms: Mapped[float | None]
    alert_p95_ms: Mapped[float | None]
    errors: Mapped[int]
    process_bytes: Mapped[int] = mapped_column(BigInteger)


class ErrorReport(IdMixin, Base):
    """The same error at the same place, counted."""

    __tablename__ = "error_reports"
    __table_args__ = (UniqueConstraint("fingerprint"),)

    fingerprint: Mapped[str] = mapped_column(String(64))
    logger: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(String(300))
    exception: Mapped[str | None] = mapped_column(String(80))
    location: Mapped[str] = mapped_column(String(200))
    count: Mapped[int]
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime] = mapped_column(index=True)
