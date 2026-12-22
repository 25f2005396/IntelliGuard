"""Floor plans, and how much movement there was. Totals only, never single tracks."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin

AREA_KINDS = ("restricted", "monitored", "other")
SUBJECTS = ("person", "vehicle")


class FloorPlan(IdMixin, TimestampMixin, Base):
    __tablename__ = "floor_plans"

    name: Mapped[str] = mapped_column(String(80), unique=True)
    level: Mapped[int]
    # The picture is a file. Without one, cameras can still be arranged on an empty sheet.
    storage_key: Mapped[str | None] = mapped_column(String(200))
    width: Mapped[int | None]
    height: Mapped[int | None]
    placements: Mapped[list[CameraPlacement]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )
    areas: Mapped[list[FloorArea]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="FloorArea.name"
    )


class CameraPlacement(IdMixin, Base):
    """Where a camera is and roughly what it sees. Drawn by hand, so it guarantees nothing."""

    __tablename__ = "camera_placements"
    __table_args__ = (
        CheckConstraint("x BETWEEN 0 AND 1 AND y BETWEEN 0 AND 1", name="position"),
        CheckConstraint("angle BETWEEN 10 AND 360", name="angle"),
        CheckConstraint("reach > 0 AND reach <= 1", name="reach"),
    )

    floor_plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("floor_plans.id", ondelete="CASCADE"), index=True
    )
    camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), unique=True
    )
    x: Mapped[float]
    y: Mapped[float]
    # Degrees, clockwise from the right.
    direction: Mapped[float]
    angle: Mapped[float]
    # As a fraction of the width of the plan.
    reach: Mapped[float]


class FloorArea(IdMixin, Base):
    __tablename__ = "floor_areas"
    __table_args__ = (CheckConstraint("kind IN ('restricted', 'monitored', 'other')", name="kind"),)

    floor_plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("floor_plans.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(12))
    polygon: Mapped[list[Any]] = mapped_column(JSON)
    # The zone in the picture of a camera that shows this area. Its events are shown here.
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("zones.id", ondelete="SET NULL"), index=True
    )


class MovementTotal(IdMixin, Base):
    """What a camera saw in one period, added up. Kept longer than the tracks it is made from."""

    __tablename__ = "movement_totals"
    __table_args__ = (
        UniqueConstraint("camera_id", "starts_at", "subject"),
        CheckConstraint("subject IN ('person', 'vehicle')", name="subject"),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    starts_at: Mapped[datetime] = mapped_column(index=True)
    minutes: Mapped[int]
    subject: Mapped[str] = mapped_column(String(8))
    # How long the camera was watching, so averages stay right after interruptions.
    observed_seconds: Mapped[int]
    tracks: Mapped[int]
    seconds: Mapped[int]
    peak: Mapped[int]
    # [cells, their seconds, their visits] without empty cells.
    cells: Mapped[list[Any]] = mapped_column(JSON)
    # {zone: {"name", "seconds", "visits", "peak"}}
    zones: Mapped[dict[str, Any]] = mapped_column(JSON)
