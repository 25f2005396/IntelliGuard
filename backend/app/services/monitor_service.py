"""Stores a reading of the system each minute and the errors that came up."""

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.telemetry import ErrorGroup, quantile, telemetry
from app.database.base import utcnow
from app.database.session import new_session
from app.models import ErrorReport, SystemSample
from app.schemas.common import PageParams
from app.schemas.system import HistoryPointOut
from app.services.workers import Worker

logger = logging.getLogger("intelliguard.monitor")
SAMPLE_INTERVAL = 60.0
ERROR_INTERVAL = 5.0
PURGE_INTERVAL = 3600.0
MAX_POINTS = 180
_NUMBERS = tuple(HistoryPointOut.model_fields.keys() - {"at"})


class SystemMonitor:
    def __init__(self, read: Callable[[Session], SystemSample]) -> None:
        self._read = read
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, name="monitor", daemon=True)
        self._thread.start()

    @property
    def worker(self) -> Worker:
        return Worker("monitor", self._thread)

    def close(self) -> None:
        self._closing.set()
        self._thread.join(10)

    def _run(self) -> None:
        sampled_at = time.monotonic()
        purged_at = -PURGE_INTERVAL
        while not self._closing.wait(ERROR_INTERVAL):
            try:
                save_errors()
                if time.monotonic() - sampled_at >= SAMPLE_INTERVAL:
                    sampled_at = time.monotonic()
                    self.sample()
                if time.monotonic() - purged_at >= PURGE_INTERVAL:
                    purged_at = time.monotonic()
                    purge()
            except Exception:
                logger.exception("the state of the system could not be stored")
        try:
            save_errors()
        except Exception:
            logger.exception("errors could not be stored")

    def sample(self) -> None:
        with new_session() as db:
            db.add(self._read(db))
            db.commit()


def save_errors() -> None:
    groups = telemetry.take_errors()
    if not groups:
        return
    with new_session() as db:
        for group in groups:
            _merge(db, group)
        db.commit()


def _merge(db: Session, group: ErrorGroup) -> None:
    parts = (group.logger, group.message, group.exception or "", group.location)
    fingerprint = hashlib.sha256("\0".join(parts).encode()).hexdigest()
    last = datetime.fromtimestamp(group.last_seen, UTC)
    known = db.scalar(select(ErrorReport).where(ErrorReport.fingerprint == fingerprint))
    if known:
        known.count += group.count
        known.last_seen_at = last
        return
    db.add(
        ErrorReport(
            fingerprint=fingerprint,
            logger=group.logger[:80],
            message=group.message,
            exception=group.exception[:80] if group.exception else None,
            location=group.location,
            count=group.count,
            first_seen_at=datetime.fromtimestamp(group.first_seen, UTC),
            last_seen_at=last,
        )
    )


def purge() -> None:
    oldest = utcnow() - timedelta(days=get_settings().metrics_retention_days)
    with new_session() as db:
        db.execute(delete(SystemSample).where(SystemSample.observed_at < oldest))
        db.execute(delete(ErrorReport).where(ErrorReport.last_seen_at < oldest))
        db.commit()


def history(db: Session, hours: int) -> list[HistoryPointOut]:
    """Means over equal lengths of time. A length without readings is left empty."""
    until = utcnow()
    since = until - timedelta(hours=hours)
    length = max(timedelta(hours=hours) / MAX_POINTS, timedelta(minutes=1))
    rows = db.execute(
        select(SystemSample.observed_at, *(getattr(SystemSample, n) for n in _NUMBERS))
        .where(SystemSample.observed_at >= since)
        .order_by(SystemSample.observed_at)
    ).all()
    points = int(timedelta(hours=hours) / length)
    groups: list[list[tuple[float | None, ...]]] = [[] for _ in range(points)]
    for at, *numbers in rows:
        groups[min(points - 1, int((at - since) / length))].append(tuple(numbers))
    result = []
    for i, group in enumerate(groups):
        means: dict[str, float | None] = {}
        for column, name in enumerate(_NUMBERS):
            known = [v for row in group if (v := row[column]) is not None]
            # Errors are counted, everything else is measured.
            total = sum(known) if name == "errors" else sum(known) / len(known) if known else None
            means[name] = round(total, 2) if total is not None and group else None
        result.append(HistoryPointOut(at=since + i * length, **means))
    return result


def errors(db: Session, params: PageParams) -> tuple[list[ErrorReport], int]:
    total = db.scalar(select(func.count(ErrorReport.id))) or 0
    rows = db.scalars(
        select(ErrorReport)
        .order_by(ErrorReport.last_seen_at.desc(), ErrorReport.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total


def forget_errors(db: Session) -> int:
    count = db.scalar(select(func.count(ErrorReport.id))) or 0
    db.execute(delete(ErrorReport))
    return count


def in_milliseconds(values: list[float], share: float) -> float | None:
    value = quantile(values, share)
    return None if value is None else round(value * 1000, 1)
