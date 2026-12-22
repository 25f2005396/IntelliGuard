"""How events are related, what is usual for a camera, and what people say about the results."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin, utcnow
from app.models.identity import User


class CorrelationRule(IdMixin, TimestampMixin, Base):
    """Events that mean more together. Made by operators."""

    __tablename__ = "correlation_rules"
    __table_args__ = (
        CheckConstraint("scope IN ('same_object', 'same_camera', 'linked_cameras')", name="scope"),
        CheckConstraint("window_seconds BETWEEN 1 AND 86400", name="window_seconds"),
    )

    name: Mapped[str] = mapped_column(String(80), unique=True)
    event_types: Mapped[list[str]] = mapped_column(JSON)
    scope: Mapped[str] = mapped_column(String(16))
    window_seconds: Mapped[int]
    in_order: Mapped[bool] = mapped_column(default=False)
    # The least priority of the incident. None only relates the events.
    severity: Mapped[str | None] = mapped_column(String(16))
    is_enabled: Mapped[bool] = mapped_column(default=True)


class IncidentRelationship(IdMixin, Base):
    """Why two events of an incident belong together. Never changed afterwards."""

    __tablename__ = "incident_relationships"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('same_object', 'same_camera', 'repeat', 'combination')", name="kind"
        ),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    source_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("detection_events.id", ondelete="CASCADE"), index=True
    )
    target_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("detection_events.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    # Copied, so the decision stays readable after the rule has changed.
    rule_name: Mapped[str | None] = mapped_column(String(80))
    severity: Mapped[str | None] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AnomalySettings(TimestampMixin, Base):
    __tablename__ = "anomaly_settings"
    __table_args__ = (CheckConstraint("allowed_rate BETWEEN 0.001 AND 0.2", name="allowed_rate"),)

    camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True
    )
    is_enabled: Mapped[bool] = mapped_column(default=True)
    # The share of normal movement that may be reported. Smaller means fewer, rarer reports.
    allowed_rate: Mapped[float] = mapped_column(default=0.01)
    severity: Mapped[str] = mapped_column(String(16), default="low")


class AnomalyBaseline(IdMixin, Base):
    """Movement that a person declared normal. The newest one of a camera is used."""

    __tablename__ = "anomaly_baselines"
    __table_args__ = (
        Index("ix_anomaly_baselines_camera_id_created_at", "camera_id", "created_at"),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str] = mapped_column(String(254))
    covers_from: Mapped[datetime]
    covers_until: Mapped[datetime]
    # Numbers for each kind of object. No pictures and nothing that identifies anyone. Emptied
    # when a newer baseline takes over.
    samples: Mapped[dict[str, Any]] = mapped_column(JSON)
    sample_count: Mapped[int]
    # Measured on normal movement that was held back.
    flagged_rate: Mapped[float]


class OperatorFeedback(IdMixin, Base):
    """What people think of a result. Changes no model and no threshold by itself."""

    __tablename__ = "operator_feedback"
    __table_args__ = (
        CheckConstraint(
            "verdict IN ('valid', 'false_positive', 'needs_review', 'missed')", name="verdict"
        ),
        CheckConstraint("(event_id IS NULL) = (verdict = 'missed')", name="missed"),
        UniqueConstraint("event_id"),
    )

    # None for something that the software missed.
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("detection_events.id", ondelete="CASCADE")
    )
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(24))
    # When it happened.
    occurred_at: Mapped[datetime] = mapped_column(index=True)
    verdict: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    author_label: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    user: Mapped[User | None] = relationship(lazy="joined")
