"""Optional recognition of people who agreed to it.

Unknown faces are compared in memory and then forgotten: they create no record, no event and no
warning. A match is a suggestion, and nothing else in the application acts on it.
"""

import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.config import get_settings
from app.core.errors import Conflict, Invalid, NotFound
from app.database.base import utcnow
from app.database.session import new_session
from app.models import AuthorizedIdentity, Camera, FaceEmbedding, IdentitySighting
from app.schemas.common import PageParams
from app.schemas.people import IdentityIn, SightingOut
from app.services import audit_service, settings_service
from app.services.context import Actor
from app.services.vision_supervisor import VisionSupervisor
from app.vision.models import FACE_RECOGNIZER

logger = logging.getLogger("intelliguard.identities")
MAX_PORTRAITS = 5
ERRORS = {
    "no_face": "No clear face was found. Use a portrait that is sharp, bright and from the front.",
    "several_faces": "The picture shows several people. Use one that shows only this person.",
    "not_a_picture": "This file is not a picture.",
    "model_missing": "The face models are not installed on this server.",
    "model_changed": "The face models on this server are damaged. Install them again.",
}


class IdentityMatcher:
    """Compares faces with the enrolled ones, in memory."""

    def __init__(self) -> None:
        self._known: list[tuple[uuid.UUID, str, np.ndarray]] = []
        self._threshold = 1.0
        # Track -> the best match so far.
        self._found: dict[tuple[str, int], tuple[float, uuid.UUID, str]] = {}
        self._lock = threading.Lock()

    def reload(self) -> None:
        with new_session() as db:
            settings = settings_service.get_all(db)
            known = []
            if settings.face_recognition:
                for person in db.scalars(select(AuthorizedIdentity).where(_is_valid())):
                    for embedding in person.embeddings:
                        data = crypto.decrypt(embedding.encrypted_numbers)
                        if data is None:
                            logger.error("an enrolled face can no longer be decrypted")
                        elif embedding.model == FACE_RECOGNIZER.name:
                            numbers = np.array(data["numbers"], np.float32)
                            known.append((person.id, person.name, numbers))
        with self._lock:
            self._known, self._threshold = known, settings.face_threshold
            valid = {k[0] for k in known}
            self._found = {k: v for k, v in self._found.items() if v[1] in valid}

    def look(self, data: dict[str, Any]) -> None:
        face = np.array(data["face"], np.float32)
        key = (data["session_id"], data["number"])
        with self._lock:
            scores = [(float(face @ numbers), who, name) for who, name, numbers in self._known]
            best = max(scores, default=None)
            if best is None or best[0] < self._threshold:
                return
            before = self._found.get(key)
            if before and before[0] >= best[0]:
                return
            if len(self._found) > 1000:
                self._found = dict(list(self._found.items())[500:])
            self._found[key] = best
        self._save(data, best, before)

    def names(self, session_id: str) -> dict[int, tuple[str, float]]:
        with self._lock:
            return {k[1]: (v[2], v[0]) for k, v in self._found.items() if k[0] == session_id}

    @staticmethod
    def _save(
        data: dict[str, Any],
        best: tuple[float, uuid.UUID, str],
        before: tuple[float, uuid.UUID, str] | None,
    ) -> None:
        session_id, number = uuid.UUID(data["session_id"]), data["number"]
        with new_session() as db:
            if before and before[1] != best[1]:
                # A clearer look changed the suggestion. People's decisions are left alone.
                db.execute(
                    delete(IdentitySighting).where(
                        IdentitySighting.identity_id == before[1],
                        IdentitySighting.session_id == session_id,
                        IdentitySighting.track_number == number,
                        IdentitySighting.status == "possible",
                    )
                )
            row = db.scalar(
                select(IdentitySighting).where(
                    IdentitySighting.identity_id == best[1],
                    IdentitySighting.session_id == session_id,
                    IdentitySighting.track_number == number,
                )
            )
            if row is None:
                row = IdentitySighting(
                    identity_id=best[1],
                    camera_id=uuid.UUID(data["camera_id"]),
                    session_id=session_id,
                    track_number=number,
                    seen_at=datetime.fromtimestamp(data["at"], UTC),
                )
                db.add(row)
            row.similarity = round(best[0], 3)
            db.commit()


def _is_valid() -> Any:
    return AuthorizedIdentity.is_active & (AuthorizedIdentity.expires_at > utcnow())


def list_identities(db: Session) -> list[AuthorizedIdentity]:
    return list(db.scalars(select(AuthorizedIdentity).order_by(AuthorizedIdentity.name)))


def get(db: Session, identity_id: uuid.UUID) -> AuthorizedIdentity:
    identity = db.get(AuthorizedIdentity, identity_id)
    if identity is None:
        raise NotFound("This person is no longer enrolled.")
    return identity


def save(
    db: Session, actor: Actor, data: IdentityIn, identity_id: uuid.UUID | None = None
) -> AuthorizedIdentity:
    identity = get(db, identity_id) if identity_id else AuthorizedIdentity(created_by=actor.user)
    if data.expires_at <= utcnow():
        raise Invalid("Choose a date in the future.", details={"field": "expires_at"})
    if data.expires_at <= data.consent_at:
        raise Invalid("Must be later than the consent.", details={"field": "expires_at"})
    if data.consent_at > utcnow() + timedelta(days=1):
        raise Invalid("Consent cannot be in the future.", details={"field": "consent_at"})
    values = data.model_dump(exclude={"consent_given"})
    changed = [k for k, v in values.items() if getattr(identity, k) != v]
    for key, value in values.items():
        setattr(identity, key, value)
    db.add(identity)
    db.flush()
    action = "identities.update" if identity_id else "identities.create"
    audit_service.record_by(db, actor, action, _target(identity), changed=sorted(changed))
    db.commit()
    return identity


def enrol(
    db: Session, actor: Actor, supervisor: VisionSupervisor, identity_id: uuid.UUID, image: bytes
) -> AuthorizedIdentity:
    """Keeps only the numbers that describe the face, encrypted. The portrait is not saved."""
    identity = get(db, identity_id)
    if len(identity.embeddings) >= MAX_PORTRAITS:
        raise Conflict(f"At most {MAX_PORTRAITS} portraits. Remove the existing ones first.")
    db.commit()  # Reading the portrait takes a moment; hold no transaction meanwhile.
    result = supervisor.enrol(str(get_settings().models_dir), image)
    if not result.get("ok"):
        text = ERRORS.get(result.get("error", ""), "The picture could not be read. Try again.")
        raise Invalid(text, details={"field": "portrait"})
    identity.embeddings.append(
        FaceEmbedding(
            encrypted_numbers=crypto.encrypt({"numbers": result["face"]}),
            model=FACE_RECOGNIZER.name,
        )
    )
    audit_service.record_by(db, actor, "identities.enrol", _target(identity))
    db.commit()
    return identity


def forget_faces(db: Session, actor: Actor, identity_id: uuid.UUID) -> AuthorizedIdentity:
    identity = get(db, identity_id)
    identity.embeddings.clear()
    audit_service.record_by(db, actor, "identities.forget_faces", _target(identity))
    db.commit()
    return identity


def remove(db: Session, actor: Actor, identity_id: uuid.UUID) -> None:
    """Removes the person, the face data and every sighting."""
    identity = get(db, identity_id)
    # The name stays out of the log, because someone who withdraws consent wants to be forgotten.
    audit_service.record_by(db, actor, "identities.delete", ("identity", identity.id, "Removed"))
    db.execute(delete(IdentitySighting).where(IdentitySighting.identity_id == identity_id))
    db.delete(identity)
    db.commit()


def list_sightings(
    db: Session,
    params: PageParams,
    *,
    identity_id: uuid.UUID | None = None,
    status: str | None = None,
) -> tuple[list[SightingOut], int]:
    conditions = []
    if identity_id:
        conditions.append(IdentitySighting.identity_id == identity_id)
    if status:
        conditions.append(IdentitySighting.status == status)
    total = db.scalar(select(func.count(IdentitySighting.id)).where(*conditions)) or 0
    rows = db.execute(
        select(IdentitySighting, Camera.name)
        .join(Camera, Camera.id == IdentitySighting.camera_id)
        .where(*conditions)
        .order_by(IdentitySighting.seen_at.desc())
        .offset(params.offset)
        .limit(params.page_size)
    )
    return [sighting_out(s, name) for s, name in rows], total


def sighting_out(row: IdentitySighting, camera: str) -> SightingOut:
    values = {k: getattr(row, k) for k in SightingOut.model_fields if hasattr(row, k)}
    return SightingOut.model_validate(
        values | {"identity_name": row.identity.name, "camera_name": camera}
    )


def review_sighting(db: Session, actor: Actor, sighting_id: uuid.UUID, status: str) -> SightingOut:
    row = db.get(IdentitySighting, sighting_id)
    if row is None:
        raise NotFound("This sighting no longer exists.")
    if row.status != status:
        before, row.status = row.status, status
        row.reviewed_at = utcnow() if status != "possible" else None
        row.reviewed_by = actor.user.full_name if status != "possible" else None
        audit_service.record_by(
            db,
            actor,
            "identities.review",
            ("identity_sighting", row.id, f"track {row.track_number}"),
            status={"from": before, "to": status},
        )
        db.commit()
    camera = db.get(Camera, row.camera_id)
    return sighting_out(row, camera.name if camera else "Removed camera")


def purge(db: Session) -> bool:
    """Face data goes as soon as consent runs out. Returns whether anything of it was removed."""
    expired = db.scalars(
        select(AuthorizedIdentity).where(AuthorizedIdentity.expires_at <= utcnow())
    ).all()
    removed = False
    for identity in expired:
        removed |= bool(identity.embeddings)
        identity.embeddings.clear()
    oldest = utcnow() - timedelta(days=get_settings().track_retention_days)
    db.execute(delete(IdentitySighting).where(IdentitySighting.seen_at < oldest))
    db.commit()
    return removed


def _target(identity: AuthorizedIdentity) -> tuple[str, object, str]:
    # Not the name: the audit log is kept longer and seen by more people than this list.
    return ("identity", identity.id, f"Enrolled person {identity.id.hex[:8]}")
