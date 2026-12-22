"""Rules, what they found, and how people dealt with it.

A detection event is what a rule observed. An incident groups events for a person to judge. Only a
person can confirm one.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin, utcnow
from app.models.identity import User
from app.models.intelligence import OperatorFeedback

SEVERITIES = ("informational", "low", "medium", "high", "critical")
INCIDENT_STATUSES = ("new", "acknowledged", "investigating", "resolved", "false_positive")
_SEVERITY = "severity IN ('informational', 'low', 'medium', 'high', 'critical')"
EVENT_TYPES = (
    "zone_entry",
    "loitering",
    "boundary_crossing",
    "fall",
    "running",
    "sudden_movement",
    "inactivity",
    "unattended_item",
    "item_removed",
    "anomaly",
    "camera_offline",
)
ACTIVITY_KINDS = EVENT_TYPES[3:9]
_SCHEDULE_MODE = "schedule_mode IN ('camera', 'always', 'own')"


def _optional_user() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Schedule(IdMixin, TimestampMixin, Base):
    """When rules apply. Times are local to the timezone in System Settings."""

    __tablename__ = "schedules"

    name: Mapped[str] = mapped_column(String(80), unique=True)
    # [{"days": [0..6], "start": "22:00", "end": "06:00"}], where 0 is Monday.
    windows: Mapped[list[Any]] = mapped_column(JSON)
    # [{"date": "2026-12-25", "name": "Christmas", "active": true}]
    exceptions: Mapped[list[Any]] = mapped_column(JSON)


class RuleMixin(IdMixin, TimestampMixin):
    name: Mapped[str] = mapped_column(String(80))
    classes: Mapped[list[str]] = mapped_column(JSON)
    severity: Mapped[str] = mapped_column(String(16))
    is_enabled: Mapped[bool] = mapped_column(default=True)
    # "camera" follows the schedule of the camera, "own" uses schedule_id.
    schedule_mode: Mapped[str] = mapped_column(String(8), default="camera")

    @declared_attr
    def camera_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))

    @declared_attr
    def schedule_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(ForeignKey("schedules.id", ondelete="RESTRICT"), index=True)


class Zone(RuleMixin, Base):
    __tablename__ = "zones"
    __table_args__ = (
        UniqueConstraint("camera_id", "name"),
        CheckConstraint("kind IN ('restricted', 'monitored')", name="kind"),
        CheckConstraint(_SEVERITY, name="severity"),
        CheckConstraint(_SCHEDULE_MODE, name="schedule_mode"),
        CheckConstraint("dwell_seconds BETWEEN 1 AND 86400", name="dwell_seconds"),
        CheckConstraint("importance IN ('low', 'normal', 'high')", name="importance"),
    )

    # Entering a restricted zone is an event. In a monitored zone only staying too long is.
    kind: Mapped[str] = mapped_column(String(12))
    # [[x, y], ...] as fractions of the picture.
    polygon: Mapped[list[Any]] = mapped_column(JSON)
    dwell_seconds: Mapped[int | None]
    # Raises or lowers the priority of what happens here.
    importance: Mapped[str] = mapped_column(String(8), default="normal")


class Boundary(RuleMixin, Base):
    __tablename__ = "boundaries"
    __table_args__ = (
        UniqueConstraint("camera_id", "name"),
        CheckConstraint("direction IN ('both', 'forward', 'backward')", name="direction"),
        CheckConstraint(_SEVERITY, name="severity"),
        CheckConstraint(_SCHEDULE_MODE, name="schedule_mode"),
    )

    line: Mapped[list[Any]] = mapped_column(JSON)
    direction: Mapped[str] = mapped_column(String(8))


class ActivityRule(RuleMixin, Base):
    """What people do, or what happens to their things, anywhere in the picture."""

    __tablename__ = "activity_rules"
    __table_args__ = (
        UniqueConstraint("camera_id", "name"),
        CheckConstraint(f"kind IN {ACTIVITY_KINDS}", name="kind"),
        CheckConstraint(_SEVERITY, name="severity"),
        CheckConstraint(_SCHEDULE_MODE, name="schedule_mode"),
        CheckConstraint("seconds BETWEEN 1 AND 86400", name="seconds"),
    )

    kind: Mapped[str] = mapped_column(String(20))
    # How long it must last. None for falls and sudden movement.
    seconds: Mapped[int | None]
    # Only for falls: how clear the fall must be, from 0 to 1.
    min_confidence: Mapped[float] = mapped_column(default=0.0)


class Incident(IdMixin, TimestampMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('new', 'acknowledged', 'investigating', 'resolved', 'false_positive')",
            name="status",
        ),
        CheckConstraint(_SEVERITY.replace("severity", "priority", 1), name="priority"),
        Index("ix_incidents_status_priority_last_event_at", "status", "priority", "last_event_at"),
    )

    number: Mapped[int] = mapped_column(unique=True)
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="new")
    priority: Mapped[str] = mapped_column(String(16))
    priority_reason: Mapped[str] = mapped_column(String(600))
    # From 0 to 100, and what it consists of: [[text, points], ...].
    priority_score: Mapped[int] = mapped_column(default=0)
    priority_factors: Mapped[list[Any]] = mapped_column(JSON, default=list)
    # Set when a person decided. The software then leaves the priority alone.
    priority_set_by: Mapped[str | None] = mapped_column(String(254))
    # Set when a person opened the incident by hand.
    opened_by: Mapped[str | None] = mapped_column(String(254))
    description: Mapped[str] = mapped_column(Text, default="")
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cameras.id", ondelete="SET NULL"), index=True
    )
    # Kept as text, so records still make sense after the camera is removed.
    camera_name: Mapped[str] = mapped_column(String(80))
    first_event_at: Mapped[datetime]
    last_event_at: Mapped[datetime] = mapped_column(index=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # Set when a person has judged that this really was a security incident.
    confirmed_at: Mapped[datetime | None]
    confirmed_by_id: Mapped[uuid.UUID | None] = _optional_user()
    closed_at: Mapped[datetime | None]
    # Excludes the evidence and this record from automatic removal.
    keep_evidence: Mapped[bool] = mapped_column(default=False)

    assignee: Mapped[User | None] = relationship(lazy="joined", foreign_keys=[assignee_id])
    confirmed_by: Mapped[User | None] = relationship(lazy="joined", foreign_keys=[confirmed_by_id])


class DetectionEvent(IdMixin, Base):
    __tablename__ = "detection_events"
    __table_args__ = (
        CheckConstraint(f"type IN {EVENT_TYPES}", name="type"),
        CheckConstraint(_SEVERITY, name="severity"),
        CheckConstraint(
            "evidence_status IN ('none', 'pending', 'ready', 'partial', 'failed', 'expired')",
            name="evidence_status",
        ),
        Index("ix_detection_events_camera_id_occurred_at", "camera_id", "occurred_at"),
        Index("ix_detection_events_type_occurred_at", "type", "occurred_at"),
    )

    type: Mapped[str] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(String(16))
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cameras.id", ondelete="SET NULL")
    )
    camera_name: Mapped[str] = mapped_column(String(80))
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("zones.id", ondelete="SET NULL"), index=True
    )
    boundary_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("boundaries.id", ondelete="SET NULL"), index=True
    )
    activity_rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("activity_rules.id", ondelete="SET NULL"), index=True
    )
    rule_name: Mapped[str] = mapped_column(String(80))
    # None for informational events outside any incident.
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    # Why it belongs to that incident: opened, same_object, same_camera or combination.
    grouped_by: Mapped[str | None] = mapped_column(String(16))
    # No foreign key, because track history is removed much sooner than events.
    # These five are empty for events about a camera itself.
    session_id: Mapped[uuid.UUID | None]
    track_number: Mapped[int | None]
    class_name: Mapped[str | None] = mapped_column(String(20))
    confidence: Mapped[float | None]
    model: Mapped[str | None] = mapped_column(String(40))
    occurred_at: Mapped[datetime] = mapped_column(index=True)
    ended_at: Mapped[datetime | None]
    end_reason: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    summary: Mapped[str] = mapped_column(String(400))
    details: Mapped[dict[str, Any]] = mapped_column(JSON)
    evidence_status: Mapped[str] = mapped_column(String(8), default="pending")
    evidence_error: Mapped[str | None] = mapped_column(String(40))

    incident: Mapped[Incident | None] = relationship()
    feedback: Mapped[OperatorFeedback | None] = relationship(lazy="selectin", viewonly=True)
    evidence: Mapped[list[Evidence]] = relationship(
        lazy="selectin", order_by="Evidence.kind.desc()", passive_deletes=True
    )


class Evidence(IdMixin, Base):
    """Metadata only. The files are in the storage folder."""

    __tablename__ = "evidence"
    __table_args__ = (CheckConstraint("kind IN ('snapshot', 'clip')", name="kind"),)

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("detection_events.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8))
    storage_key: Mapped[str] = mapped_column(String(120), unique=True)
    media_type: Mapped[str] = mapped_column(String(40))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    width: Mapped[int]
    height: Mapped[int]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)

    event: Mapped[DetectionEvent] = relationship(viewonly=True)


class Alert(IdMixin, Base):
    """Tells people about a new or more serious incident. Kept, so none is missed while offline."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint("status IN ('new', 'acknowledged', 'resolved')", name="status"),
        CheckConstraint(_SEVERITY, name="severity"),
        Index("ix_alerts_status_created_at", "status", "created_at"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("detection_events.id", ondelete="CASCADE"), index=True
    )
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(String(400))
    status: Mapped[str] = mapped_column(String(16), default="new")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    acknowledged_at: Mapped[datetime | None]
    acknowledged_by_id: Mapped[uuid.UUID | None] = _optional_user()
    resolved_at: Mapped[datetime | None]

    incident: Mapped[Incident] = relationship(lazy="joined", innerjoin=True)
    acknowledged_by: Mapped[User | None] = relationship(lazy="joined")


class IncidentActivity(IdMixin, Base):
    """Notes and changes made by people, shown in the timeline. Never edited."""

    __tablename__ = "incident_activity"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('note', 'status', 'assignment', 'confirmation', 'retention', 'priority')",
            name="kind",
        ),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    author_id: Mapped[uuid.UUID | None] = _optional_user()
    author_label: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
