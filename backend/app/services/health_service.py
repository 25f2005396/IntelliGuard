"""Writes camera health history on its own thread, so slow storage never delays live data."""

import logging
import queue
import threading
import time
import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import Camera, CameraHealth
from app.schemas.camera import CameraStatus
from app.schemas.common import PageParams
from app.services.workers import Worker

logger = logging.getLogger("intelliguard.health")
SAMPLE_INTERVAL = 60.0
PURGE_INTERVAL = 3600.0


class HealthRecorder:
    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[CameraStatus, bool] | None] = queue.Queue(10_000)
        self._sampled_at: dict[str, float] = {}
        self._purged_at = -PURGE_INTERVAL
        self._thread = threading.Thread(target=self._run, name="health", daemon=True)
        self._thread.start()

    @property
    def worker(self) -> Worker:
        return Worker("health", self._thread, self._queue)

    def record(self, status: CameraStatus, changed: bool) -> None:
        now = time.monotonic()
        if not changed and now - self._sampled_at.get(status.camera_id, 0.0) < SAMPLE_INTERVAL:
            return
        self._sampled_at[status.camera_id] = now
        try:
            self._queue.put_nowait((status, changed))
        except queue.Full:
            logger.warning("health history is falling behind; an entry was dropped")

    def flush(self) -> None:
        self._queue.join()

    def close(self) -> None:
        self._queue.put(None)
        self._thread.join(5)

    def _run(self) -> None:
        while (item := self._queue.get()) is not None:
            try:
                self._write(*item)
            except IntegrityError:
                pass  # The camera was deleted in the meantime.
            except Exception:
                logger.exception("health history could not be written")
            finally:
                self._queue.task_done()
        self._queue.task_done()

    def _write(self, status: CameraStatus, changed: bool) -> None:
        now = utcnow()
        camera_id = uuid.UUID(status.camera_id)
        with new_session() as db:
            db.add(
                CameraHealth(
                    camera_id=camera_id,
                    observed_at=now,
                    is_transition=changed,
                    **status.model_dump(
                        include={"status", "error", "captured_fps", "processed_fps", "latency_ms"}
                    ),
                )
            )
            if status.status == "online":
                db.execute(
                    update(Camera).where(Camera.id == camera_id).values(last_connected_at=now)
                )
            if time.monotonic() - self._purged_at >= PURGE_INTERVAL:
                self._purged_at = time.monotonic()
                oldest = now - timedelta(days=get_settings().health_retention_days)
                db.execute(delete(CameraHealth).where(CameraHealth.observed_at < oldest))
            db.commit()


def connection_history(
    db: Session, camera_id: uuid.UUID, params: PageParams
) -> tuple[list[CameraHealth], int]:
    conditions = (CameraHealth.camera_id == camera_id, CameraHealth.is_transition)
    total = db.scalar(select(func.count(CameraHealth.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(CameraHealth)
        .where(*conditions)
        .order_by(CameraHealth.observed_at.desc())
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total
