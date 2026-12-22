"""Labelled datasets, and measurements of models on them."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin

DATASET_KINDS = ("detection", "tracking", "movement")


class Dataset(IdMixin, TimestampMixin, Base):
    """A checked version of a folder. Its files are never changed or copied by the application."""

    __tablename__ = "datasets"
    __table_args__ = (
        UniqueConstraint("name", "version"),
        CheckConstraint("status IN ('checking', 'ready', 'invalid', 'failed')", name="status"),
    )

    name: Mapped[str] = mapped_column(String(80))
    version: Mapped[int]
    # Name of a folder in storage/datasets.
    folder: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str | None] = mapped_column(String(12))
    description: Mapped[str] = mapped_column(Text, default="")
    license: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(10), default="checking")
    error: Mapped[str | None] = mapped_column(String(300))
    # Over the names and contents of all files.
    checksum: Mapped[str] = mapped_column(String(64), default="")
    statistics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    problems: Mapped[list[Any]] = mapped_column(JSON, default=list)
    errors: Mapped[int] = mapped_column(default=0)
    warnings: Mapped[int] = mapped_column(default=0)
    author_label: Mapped[str] = mapped_column(String(120))


class Experiment(IdMixin, TimestampMixin, Base):
    """One measurement with everything needed to repeat it. Results are never edited."""

    __tablename__ = "experiments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed', 'cancelled')", name="status"
        ),
    )

    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12))
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("datasets.id", ondelete="RESTRICT"), index=True
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)
    error: Mapped[str | None] = mapped_column(String(300))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    rows: Mapped[list[Any]] = mapped_column(JSON, default=list)
    curve: Mapped[list[Any]] = mapped_column(JSON, default=list)
    environment: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    repeat_of: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="SET NULL")
    )
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    author_label: Mapped[str] = mapped_column(String(120))
    dataset: Mapped[Dataset] = relationship(lazy="joined")
