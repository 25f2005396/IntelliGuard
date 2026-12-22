"""Possible movements between cameras, and enrolled identities with their consent.

Both are optional. A match is always a suggestion with a score, which a person may confirm.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin, utcnow
from app.models.identity import User

_REVIEW = "status IN ('possible', 'confirmed', 'rejected')"


class CameraLink(IdMixin, TimestampMixin, Base):
    """People can walk from one camera to another within this time."""

    __tablename__ = "camera_links"
    __table_args__ = (
        UniqueConstraint("from_camera_id", "to_camera_id"),
        CheckConstraint("from_camera_id <> to_camera_id", name="different_cameras"),
        CheckConstraint("min_seconds >= 0 AND max_seconds > min_seconds", name="seconds"),
    )

    from_camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    to_camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), index=True
    )
    min_seconds: Mapped[int]
    max_seconds: Mapped[int]
    both_ways: Mapped[bool] = mapped_column(default=True)


class ReviewMixin:
    status: Mapped[str] = mapped_column(String(10), default="possible")
    reviewed_at: Mapped[datetime | None]
    # The name is kept, so the decision can still be traced after the account is gone.
    reviewed_by: Mapped[str | None] = mapped_column(String(254))


class TrackAssociation(IdMixin, ReviewMixin, Base):
    """Someone who left one camera and someone who appeared at another looked alike."""

    __tablename__ = "track_associations"
    __table_args__ = (
        CheckConstraint(_REVIEW, name="status"),
        UniqueConstraint("from_session_id", "from_number", "to_session_id", "to_number"),
        Index("ix_track_associations_to", "to_session_id", "to_number"),
    )

    from_camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), index=True
    )
    # No foreign keys, because tracks are written later than matches are found.
    from_session_id: Mapped[uuid.UUID]
    from_number: Mapped[int]
    left_at: Mapped[datetime]
    to_camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), index=True
    )
    to_session_id: Mapped[uuid.UUID]
    to_number: Mapped[int]
    appeared_at: Mapped[datetime] = mapped_column(index=True)
    # Both from 0 to 1. The score is their weighted mean, not a probability.
    colour_score: Mapped[float]
    time_score: Mapped[float]
    score: Mapped[float]
    from_picture: Mapped[str] = mapped_column(String(120))
    to_picture: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class AuthorizedIdentity(IdMixin, TimestampMixin, Base):
    """Someone who agreed to be recognised. The portrait is not kept."""

    __tablename__ = "authorized_identities"

    name: Mapped[str] = mapped_column(String(120))
    reference: Mapped[str] = mapped_column(String(80), default="")
    # What the person agreed to, and where the signed form is.
    consent_note: Mapped[str] = mapped_column(String(400))
    consent_at: Mapped[datetime]
    expires_at: Mapped[datetime] = mapped_column(index=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    created_by: Mapped[User | None] = relationship(lazy="joined")
    embeddings: Mapped[list[FaceEmbedding]] = relationship(
        lazy="selectin", passive_deletes=True, cascade="all, delete-orphan"
    )


class FaceEmbedding(IdMixin, Base):
    __tablename__ = "face_embeddings"

    identity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("authorized_identities.id", ondelete="CASCADE"), index=True
    )
    # Encrypted with the key for camera credentials. Never leaves the server.
    encrypted_numbers: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class IdentitySighting(IdMixin, ReviewMixin, Base):
    """A track that may be an enrolled person. Unknown faces leave no record."""

    __tablename__ = "identity_sightings"
    __table_args__ = (
        CheckConstraint(_REVIEW, name="status"),
        UniqueConstraint("identity_id", "session_id", "track_number"),
    )

    identity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("authorized_identities.id", ondelete="CASCADE"), index=True
    )
    camera_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"), index=True
    )
    session_id: Mapped[uuid.UUID]
    track_number: Mapped[int]
    seen_at: Mapped[datetime] = mapped_column(index=True)
    similarity: Mapped[float]

    identity: Mapped[AuthorizedIdentity] = relationship(lazy="joined")
