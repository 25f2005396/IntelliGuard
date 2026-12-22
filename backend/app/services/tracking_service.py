"""Keeps the history of tracks: when something was seen, where it moved and how certain it was."""

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import TrackedObject, TrackingSession
from app.schemas.common import PageParams
from app.services import movement_service
from app.services.workers import Worker

logger = logging.getLogger("intelliguard.tracking")
WRITE_INTERVAL = 2.0
PURGE_INTERVAL = 3600.0
TOTALS_INTERVAL = 300.0
MAX_PATH = 300


@dataclass
class _Track:
    number: int
    first_seen: float
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    class_name: str = ""
    status: str = "active"
    last_seen: float = 0.0
    best: float = 0.0
    total: float = 0.0
    count: int = 0
    path: list[list[float]] = field(default_factory=list)
    saved: bool = False
    changed: bool = True

    def see(self, data: dict[str, Any]) -> None:
        self.changed = True
        self.class_name = data["class_name"]
        self.status = "lost" if data["lost"] else "active"
        if data["lost"]:
            return  # The box is only a prediction now.
        self.last_seen = data["last_seen"]
        self.best = max(self.best, data["confidence"])
        self.total += data["confidence"]
        self.count += 1
        x1, _, x2, y2 = data["box"]
        point = [round(self.last_seen - self.first_seen, 1), round((x1 + x2) / 2, 4), y2]
        if self.path:
            last = self.path[-1]
            moved = abs(point[1] - last[1]) + abs(point[2] - last[2])
            if point[0] - last[0] < (0.2 if moved >= 0.02 else 1.0):
                return
        self.path.append(point)
        if len(self.path) > MAX_PATH:
            self.path = self.path[::2]  # Coarser, but still the whole way.

    def values(self) -> dict[str, Any]:
        return {
            "class_name": self.class_name,
            "status": self.status,
            "last_seen_at": _when(self.last_seen),
            "best_confidence": round(self.best, 3),
            "mean_confidence": round(self.total / max(self.count, 1), 3),
            "path": list(self.path),
        }


@dataclass
class _Session:
    id: uuid.UUID
    camera_id: uuid.UUID
    model: str
    started: float
    tracks: dict[int, _Track] = field(default_factory=dict)
    finished: list[_Track] = field(default_factory=list)
    ended_at: datetime | None = None
    saved: bool = False


class TrackRecorder:
    """Collects tracks in memory and writes changes in batches on its own thread."""

    def __init__(self) -> None:
        self._sessions: dict[str, _Session] = {}
        self._ended: list[_Session] = []
        self._lock = threading.Lock()
        self._writing = threading.Lock()
        self._closing = threading.Event()
        self._purged_at = -PURGE_INTERVAL
        self._added_up_at = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="tracks", daemon=True)
        self._thread.start()

    @property
    def worker(self) -> Worker:
        return Worker("tracks", self._thread)

    def observe(self, data: dict[str, Any], model: str) -> None:
        camera_id = data["camera_id"]
        session_id = uuid.UUID(data["session_id"])
        with self._lock:
            session = self._sessions.get(camera_id)
            if session is None or session.id != session_id:
                self._end(camera_id)
                session = _Session(session_id, uuid.UUID(camera_id), model, data["captured_at"])
                self._sessions[camera_id] = session
            present = set()
            for item in data["tracks"]:
                number = item["number"]
                present.add(number)
                track = session.tracks.get(number)
                if track is None:
                    track = session.tracks[number] = _Track(number, item["first_seen"])
                track.see(item)
            for number in session.tracks.keys() - present:
                self._finish(session, number)

    def end_camera(self, camera_id: str) -> None:
        with self._lock:
            self._end(camera_id)

    def _end(self, camera_id: str) -> None:
        session = self._sessions.pop(camera_id, None)
        if session:
            for number in list(session.tracks):
                self._finish(session, number)
            session.ended_at = utcnow()
            self._ended.append(session)

    @staticmethod
    def _finish(session: _Session, number: int) -> None:
        track = session.tracks.pop(number)
        track.status, track.changed = "ended", True
        session.finished.append(track)

    def flush(self) -> None:
        with self._writing:
            with self._lock:
                sessions = [*self._ended, *self._sessions.values()]
                self._ended = []
            for session in sessions:
                try:
                    self._write(session)
                except IntegrityError:
                    pass  # The camera was deleted in the meantime.
                except Exception:
                    logger.exception("track history could not be written")

    def close(self) -> None:
        with self._lock:
            for camera_id in list(self._sessions):
                self._end(camera_id)
        self._closing.set()
        self._thread.join(5)

    def _run(self) -> None:
        while not self._closing.wait(WRITE_INTERVAL):
            self.flush()
            if time.monotonic() - self._added_up_at >= TOTALS_INTERVAL:
                self._added_up_at = time.monotonic()
                self._add_up()
            if time.monotonic() - self._purged_at >= PURGE_INTERVAL:
                self._purged_at = time.monotonic()
                self._add_up()  # Before the tracks it needs are gone.
                try:
                    with new_session() as db:
                        purge(db)
                except Exception:
                    logger.exception("old tracks could not be removed")
        self.flush()

    @staticmethod
    def _add_up() -> None:
        try:
            with new_session() as db:
                movement_service.store_finished(db)
        except Exception:
            logger.exception("movement could not be added up")

    def _write(self, session: _Session) -> None:
        with self._lock:
            tracks = [t for t in (*session.finished, *session.tracks.values()) if t.changed]
            session.finished = []
            new = [
                {
                    "id": t.id,
                    "session_id": session.id,
                    "camera_id": session.camera_id,
                    "track_number": t.number,
                    "first_seen_at": _when(t.first_seen),
                    **t.values(),
                }
                for t in tracks
                if not t.saved
            ]
            known = [{"row_id": t.id, **t.values()} for t in tracks if t.saved]
            for track in tracks:
                track.saved, track.changed = True, False
            new_session_row = not session.saved
            session.saved = True
        with new_session() as db:
            if new_session_row:
                db.add(
                    TrackingSession(
                        id=session.id,
                        camera_id=session.camera_id,
                        model=session.model,
                        started_at=_when(session.started),
                        ended_at=session.ended_at,
                    )
                )
                db.flush()
            elif session.ended_at:
                db.execute(
                    update(TrackingSession)
                    .where(TrackingSession.id == session.id)
                    .values(ended_at=session.ended_at)
                )
            if new:
                db.execute(insert(TrackedObject), new)
            if known:
                table = TrackedObject.__table__
                db.connection().execute(
                    update(table).where(table.c.id == bindparam("row_id")), known
                )
            db.commit()


def purge(db: Session) -> None:
    oldest = utcnow() - timedelta(days=get_settings().track_retention_days)
    db.execute(delete(TrackedObject).where(TrackedObject.last_seen_at < oldest))
    db.execute(delete(TrackingSession).where(TrackingSession.ended_at < oldest))
    db.commit()


def close_interrupted(db: Session) -> None:
    """After a crash, nothing recorded earlier can still be in view."""
    db.execute(update(TrackedObject).where(TrackedObject.status != "ended").values(status="ended"))
    db.execute(
        update(TrackingSession).where(TrackingSession.ended_at.is_(None)).values(ended_at=utcnow())
    )
    db.commit()


def list_tracks(
    db: Session,
    camera_id: uuid.UUID,
    params: PageParams,
    *,
    class_name: str | None = None,
) -> tuple[list[TrackedObject], int]:
    conditions = [TrackedObject.camera_id == camera_id]
    if class_name:
        conditions.append(TrackedObject.class_name == class_name)
    total = db.scalar(select(func.count(TrackedObject.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(TrackedObject)
        .where(*conditions)
        .order_by(TrackedObject.first_seen_at.desc(), TrackedObject.track_number.desc())
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total


def _when(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)
