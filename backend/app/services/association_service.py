"""Suggests where someone went after leaving one camera, for a person to check.

Compares clothing colours and walking times between cameras that an administrator has linked.
Many people dress alike, so a match is never treated as the same person: nothing is merged, and
incidents, alerts and priorities do not use it.
"""

import logging
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, Invalid, NotFound
from app.database.base import utcnow
from app.database.session import new_session
from app.models import Camera, CameraLink, TrackAssociation
from app.schemas.common import PageParams
from app.schemas.people import AssociationOut, CameraLinkIn
from app.services import audit_service
from app.services.context import Actor
from app.vision.appearance import similarity

logger = logging.getLogger("intelliguard.associations")
COLOUR_WEIGHT = 0.8
# On MOT15, 9 % of pairs of different people reach this, and 60 % of pairs of the same person.
# With 0.80 it would be 31 % and 87 %.
MIN_COLOURS = 0.90
# Several looks at someone even out a bad picture.
LOOKS = 3
MAX_MATCHES = 3


@dataclass
class _Person:
    camera_id: str
    session_id: str
    number: int
    first_seen: float
    last_seen: float
    colours: list[np.ndarray] = field(default_factory=list)
    picture: bytes = b""
    picture_size: int = 0
    compared: bool = False

    @property
    def description(self) -> np.ndarray:
        return np.mean(self.colours, axis=0)


@dataclass(frozen=True)
class _Link:
    target: str
    shortest: float
    longest: float


class Associator:
    """Works in memory. Colours are forgotten as soon as the longest walking time has passed."""

    def __init__(self) -> None:
        self._links: dict[str, list[_Link]] = {}
        self._present: dict[tuple[str, str, int], _Person] = {}
        self._gone: deque[_Person] = deque()
        self._lock = threading.Lock()

    def reload(self) -> None:
        links: dict[str, list[_Link]] = {}
        with new_session() as db:
            for link in db.scalars(select(CameraLink)):
                ends = str(link.from_camera_id), str(link.to_camera_id)
                for a, b in (ends, ends[::-1]) if link.both_ways else (ends,):
                    links.setdefault(a, []).append(_Link(b, link.min_seconds, link.max_seconds))
        with self._lock:
            self._links = links

    def look(self, data: dict[str, Any], picture: bytes) -> list[TrackAssociation]:
        """A description of someone arrived. Returns new matches, already saved."""
        key = (data["camera_id"], data["session_id"], data["number"])
        with self._lock:
            person = self._present.get(key)
            if person is None:
                person = _Person(*key, first_seen=data["at"], last_seen=data["at"])
                self._present[key] = person
            person.last_seen = data["at"]
            person.colours = [*person.colours[-9:], np.array(data["colours"], np.float32)]
            if data["size"] > person.picture_size:
                person.picture, person.picture_size = picture, data["size"]
            if person.compared or len(person.colours) < LOOKS:
                return []
            person.compared = True
            found = self._candidates(person)
        return _save(person, found) if found else []

    def observe(self, data: dict[str, Any]) -> None:
        """Learns from the tracks who is still in view."""
        now = data["captured_at"]
        with self._lock:
            if data["camera_id"] not in self._links and not self._present:
                return
            numbers = {t["number"]: t for t in data["tracks"]}
            for key, person in list(self._present.items()):
                if key[0] != data["camera_id"]:
                    continue
                track = numbers.get(key[2]) if key[1] == data["session_id"] else None
                if track is None:
                    self._leave(key)
                elif not track["lost"]:
                    person.last_seen = now
            longest = max((x.longest for v in self._links.values() for x in v), default=0)
            while self._gone and self._gone[0].last_seen < now - longest - 60:
                self._gone.popleft()

    def camera_stopped(self, camera_id: str) -> None:
        with self._lock:
            for key in [k for k in self._present if k[0] == camera_id]:
                self._leave(key)

    def _leave(self, key: tuple[str, str, int]) -> None:
        person = self._present.pop(key)
        if len(person.colours) >= LOOKS:
            self._gone.append(person)

    def _candidates(self, person: _Person) -> list[tuple[float, float, float, _Person]]:
        found = []
        # Views can overlap, so someone may still be visible at the first camera.
        for other in (*self._gone, *self._present.values()):
            link = next(
                (x for x in self._links.get(other.camera_id, []) if x.target == person.camera_id),
                None,
            )
            if link is None or len(other.colours) < LOOKS:
                continue
            walked = person.first_seen - other.last_seen
            if not link.shortest <= max(walked, 0.0) <= link.longest:
                continue
            if other.first_seen > person.first_seen:
                continue
            colours = similarity(person.description, other.description)
            # Best in the middle of the expected time, half as good at its limits.
            middle, half = (link.shortest + link.longest) / 2, (link.longest - link.shortest) / 2
            timing = 1 - 0.5 * min(abs(max(walked, 0.0) - middle) / half, 1)
            score = COLOUR_WEIGHT * colours + (1 - COLOUR_WEIGHT) * timing
            if colours >= MIN_COLOURS:
                found.append((score, colours, timing, other))
        return sorted(found, key=lambda f: -f[0])[:MAX_MATCHES]


def _save(
    person: _Person, found: list[tuple[float, float, float, _Person]]
) -> list[TrackAssociation]:
    rows = []
    with new_session() as db:
        for score, colours, timing, other in found:
            row = TrackAssociation(
                id=uuid.uuid4(),
                from_camera_id=uuid.UUID(other.camera_id),
                from_session_id=uuid.UUID(other.session_id),
                from_number=other.number,
                left_at=_when(other.last_seen),
                to_camera_id=uuid.UUID(person.camera_id),
                to_session_id=uuid.UUID(person.session_id),
                to_number=person.number,
                appeared_at=_when(person.first_seen),
                colour_score=round(colours, 3),
                time_score=round(timing, 3),
                score=round(score, 3),
                from_picture="",
                to_picture="",
            )
            for side, who in (("from", other), ("to", person)):
                key = f"associations/{row.id}-{side}.jpg"
                path = get_settings().storage_dir / key
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(who.picture)
                setattr(row, f"{side}_picture", key)
            db.add(row)
            rows.append(row)
        db.commit()
    return rows


# Links between cameras


def list_links(db: Session) -> list[CameraLink]:
    return list(db.scalars(select(CameraLink).order_by(CameraLink.created_at)))


def save_link(
    db: Session, actor: Actor, data: CameraLinkIn, link_id: uuid.UUID | None = None
) -> CameraLink:
    link = db.get(CameraLink, link_id) if link_id else CameraLink()
    if link is None:
        raise NotFound("This link no longer exists.")
    names = {}
    for name in ("from_camera_id", "to_camera_id"):
        camera = db.get(Camera, getattr(data, name))
        if camera is None:
            raise Invalid("Camera not found.", details={"field": name})
        names[name] = camera.name
    ends = {data.from_camera_id, data.to_camera_id}
    for other in list_links(db):
        if other.id != link_id and {other.from_camera_id, other.to_camera_id} == ends:
            raise Conflict("These cameras are already linked.", details={"field": "to_camera_id"})
    for key, value in data.model_dump().items():
        setattr(link, key, value)
    db.add(link)
    db.flush()
    label = f"{names['from_camera_id']} to {names['to_camera_id']}"
    action = "camera_links.update" if link_id else "camera_links.create"
    audit_service.record_by(db, actor, action, ("camera_link", link.id, label))
    db.commit()
    return link


def delete_link(db: Session, actor: Actor, link_id: uuid.UUID) -> None:
    link = db.get(CameraLink, link_id)
    if link is None:
        raise NotFound("This link no longer exists.")
    audit_service.record_by(db, actor, "camera_links.delete", ("camera_link", link.id, ""))
    db.delete(link)
    db.commit()


# Matches


def list_matches(
    db: Session,
    params: PageParams,
    *,
    camera_id: uuid.UUID | None = None,
    status: str | None = None,
) -> tuple[list[AssociationOut], int]:
    conditions = []
    if camera_id:
        conditions.append(
            or_(
                TrackAssociation.from_camera_id == camera_id,
                TrackAssociation.to_camera_id == camera_id,
            )
        )
    if status:
        conditions.append(TrackAssociation.status == status)
    total = db.scalar(select(func.count(TrackAssociation.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(TrackAssociation)
        .where(*conditions)
        .order_by(TrackAssociation.appeared_at.desc(), TrackAssociation.score.desc())
        .offset(params.offset)
        .limit(params.page_size)
    )
    return with_names(db, list(rows)), total


def with_names(db: Session, rows: list[TrackAssociation]) -> list[AssociationOut]:
    ids = {i for r in rows for i in (r.from_camera_id, r.to_camera_id)}
    names = dict(
        db.execute(select(Camera.id, Camera.name).where(Camera.id.in_(ids))).tuples().all()
    )
    return [
        AssociationOut.model_validate(
            {
                **{
                    k: getattr(r, k)
                    for k in AssociationOut.model_fields
                    if k not in ("from_camera", "to_camera")
                },
                "from_camera": names[r.from_camera_id],
                "to_camera": names[r.to_camera_id],
            }
        )
        for r in rows
    ]


def get_match(db: Session, match_id: uuid.UUID) -> TrackAssociation:
    match = db.get(TrackAssociation, match_id)
    if match is None:
        raise NotFound("This match no longer exists.")
    return match


def sequence(db: Session, match_id: uuid.UUID) -> list[AssociationOut]:
    """The most plausible way before and after a match. Rejected matches are left out."""
    match = get_match(db, match_id)
    way = [match]
    for forward in (False, True):
        step = match
        for _ in range(10):
            if forward:
                same = (TrackAssociation.from_session_id == step.to_session_id) & (
                    TrackAssociation.from_number == step.to_number
                )
            else:
                same = (TrackAssociation.to_session_id == step.from_session_id) & (
                    TrackAssociation.to_number == step.from_number
                )
            options = db.scalars(
                select(TrackAssociation).where(same, TrackAssociation.status != "rejected")
            ).all()
            step = max(
                (o for o in options if o not in way),
                key=lambda o: (o.status == "confirmed", o.score),
                default=None,
            )
            if step is None:
                break
            way = [*way, step] if forward else [step, *way]
    return with_names(db, way)


def picture_path(db: Session, match_id: uuid.UUID, side: str) -> Path:
    match = get_match(db, match_id)
    path = get_settings().storage_dir / getattr(match, f"{side}_picture")
    if not path.is_file():
        raise NotFound("The picture is missing on the server.")
    return path


def review(db: Session, actor: Actor, match_id: uuid.UUID, status: str) -> TrackAssociation:
    match = get_match(db, match_id)
    if match.status != status:
        before, match.status = match.status, status
        match.reviewed_at = utcnow() if status != "possible" else None
        match.reviewed_by = actor.user.full_name if status != "possible" else None
        audit_service.record_by(
            db,
            actor,
            "associations.review",
            ("association", match.id, f"{match.from_number} → {match.to_number}"),
            status={"from": before, "to": status},
        )
        db.commit()
    return match


def purge(db: Session) -> None:
    """As old as tracks may become. Also removes pictures that no record points to."""
    oldest = utcnow() - timedelta(days=get_settings().track_retention_days)
    db.execute(delete(TrackAssociation).where(TrackAssociation.appeared_at < oldest))
    db.commit()
    known = {
        name
        for row in db.execute(select(TrackAssociation.from_picture, TrackAssociation.to_picture))
        for name in row
    }
    root = get_settings().storage_dir
    for path in (root / "associations").glob("*.jpg"):
        # A picture is written a moment before its record.
        fresh = path.stat().st_mtime > utcnow().timestamp() - 60
        if not fresh and path.relative_to(root).as_posix() not in known:
            path.unlink(missing_ok=True)


def _when(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)
