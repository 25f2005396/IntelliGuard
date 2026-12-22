"""Adds tracks up into periods, and answers questions about how busy places are."""

import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Invalid
from app.database.base import utcnow
from app.models import Camera, MovementTotal, TrackedObject, TrackingSession, Zone
from app.rules.occupancy import CELLS, COLUMNS, ROWS, summarise
from app.schemas.site import HeatmapOut, HourOut, MovementOut, Subject, ZoneUseOut
from app.services import settings_service

logger = logging.getLogger("intelliguard.movement")
CLASSES: dict[str, tuple[str, ...]] = {
    "person": ("person",),
    "vehicle": ("bicycle", "car", "motorcycle", "bus", "truck"),
}
# Tracks are written every two seconds. After this, a period does not change any more.
SETTLED = timedelta(minutes=1)
MAX_DAYS = 92


def _floor(moment: datetime, minutes: int) -> datetime:
    size = minutes * 60
    return datetime.fromtimestamp(moment.timestamp() // size * size, UTC)


def _missing(
    db: Session, camera_id: uuid.UUID, since: datetime, until: datetime
) -> list[tuple[datetime, int]]:
    """Periods in which the camera watched and that are not stored yet, with observed seconds."""
    minutes = get_settings().analytics_minutes
    length = timedelta(minutes=minutes)
    now = utcnow()
    oldest = now - timedelta(days=get_settings().track_retention_days)
    first = _floor(max(since, oldest), minutes)
    stored = db.execute(
        select(MovementTotal.starts_at, MovementTotal.minutes).where(
            MovementTotal.camera_id == camera_id,
            MovementTotal.starts_at > first - timedelta(hours=1),
            MovementTotal.starts_at < until,
        )
    ).all()
    # In steps of a quarter of an hour, because the length of a period can be changed later.
    covered = {start + timedelta(minutes=m) for start, size in stored for m in range(0, size, 15)}
    sessions = db.execute(
        select(TrackingSession.started_at, TrackingSession.ended_at).where(
            TrackingSession.camera_id == camera_id,
            TrackingSession.started_at < until,
            or_(TrackingSession.ended_at.is_(None), TrackingSession.ended_at > first),
        )
    ).all()
    observed: dict[datetime, float] = defaultdict(float)
    for started, ended in sessions:
        ended = min(ended or now, now)
        start = _floor(max(started, first), minutes)
        while start < min(ended, until):
            overlap = min(ended, start + length) - max(started, start)
            observed[start] += max(0.0, overlap.total_seconds())
            start += length
    return [
        (start, min(round(seconds), minutes * 60))
        for start, seconds in sorted(observed.items())
        if not any(start + timedelta(minutes=m) in covered for m in range(0, minutes, 15))
    ]


def _add_up(
    db: Session, camera_id: uuid.UUID, start: datetime, observed: int
) -> list[MovementTotal]:
    minutes = get_settings().analytics_minutes
    end = start + timedelta(minutes=minutes)
    zones = db.scalars(select(Zone).where(Zone.camera_id == camera_id)).all()
    rows = db.execute(
        select(TrackedObject.class_name, TrackedObject.first_seen_at, TrackedObject.path).where(
            TrackedObject.camera_id == camera_id,
            TrackedObject.first_seen_at < end,
            TrackedObject.last_seen_at >= start,
        )
    ).all()
    out = []
    for subject, classes in CLASSES.items():
        totals = summarise(
            [(first.timestamp(), path) for name, first, path in rows if name in classes],
            start.timestamp(),
            minutes * 60,
            {str(z.id): z.polygon for z in zones},
        )
        used = np.flatnonzero(totals.visits)
        out.append(
            MovementTotal(
                camera_id=camera_id,
                starts_at=start,
                minutes=minutes,
                subject=subject,
                observed_seconds=observed,
                tracks=totals.tracks,
                seconds=totals.seconds,
                peak=totals.peak,
                cells=[used.tolist(), totals.dwell[used].tolist(), totals.visits[used].tolist()],
                zones={
                    str(z.id): {
                        "name": z.name,
                        "seconds": totals.zones[str(z.id)].seconds,
                        "visits": totals.zones[str(z.id)].visits,
                        "peak": totals.zones[str(z.id)].peak,
                    }
                    for z in zones
                },
            )
        )
    return out


def store_finished(db: Session) -> int:
    """Stores every period that is over, and removes those kept long enough."""
    minutes, now = get_settings().analytics_minutes, utcnow()
    last = _floor(now - SETTLED, minutes)
    count = 0
    for camera_id in db.scalars(select(Camera.id)).all():
        since = now - timedelta(days=get_settings().track_retention_days)
        for start, observed in _missing(db, camera_id, since, last):
            if start + timedelta(minutes=minutes) <= last:
                db.add_all(_add_up(db, camera_id, start, observed))
                count += 1
                db.commit()  # A short transaction each, so nothing else waits.
    oldest = now - timedelta(days=get_settings().analytics_retention_days)
    db.execute(delete(MovementTotal).where(MovementTotal.starts_at < oldest))
    db.commit()
    return count


def heatmap(
    db: Session,
    camera_id: uuid.UUID,
    since: datetime,
    until: datetime,
    subject: Subject,
    *,
    compare: bool,
) -> HeatmapOut:
    settings = get_settings()
    if since >= until:
        raise Invalid("The start must be before the end.", details={"field": "since"})
    if until - since > timedelta(days=MAX_DAYS):
        raise Invalid(f"Choose at most {MAX_DAYS} days.", details={"field": "since"})
    minutes = settings.analytics_minutes
    since, until = _floor(since, minutes), min(until, utcnow())
    zone = ZoneInfo(settings_service.get_all(db).timezone)
    current = _movement(db, camera_id, since, until, subject, zone)
    previous = None
    if compare:
        # Up to the same moment, so a day that is not over is compared with the same part of a day.
        length = timedelta(days=max(1, -(-(until - since) // timedelta(days=1))))
        previous = _movement(db, camera_id, since - length, until - length, subject, zone)
    return HeatmapOut(
        camera_id=camera_id,
        subject=subject,
        min_tracks=settings.analytics_min_tracks,
        retention_days=settings.analytics_retention_days,
        current=current,
        previous=previous,
    )


def _movement(
    db: Session,
    camera_id: uuid.UUID,
    since: datetime,
    until: datetime,
    subject: Subject,
    zone: ZoneInfo,
) -> MovementOut:
    rows = list(
        db.scalars(
            select(MovementTotal).where(
                MovementTotal.camera_id == camera_id,
                MovementTotal.subject == subject,
                MovementTotal.starts_at >= since,
                MovementTotal.starts_at < until,
            )
        )
    )
    # What is not stored yet, such as the current period, is added up now.
    for start, observed in _missing(db, camera_id, since, until):
        if start >= since:
            rows += [t for t in _add_up(db, camera_id, start, observed) if t.subject == subject]
    dwell, visits = np.zeros(CELLS), np.zeros(CELLS, dtype=np.int64)
    for row in rows:
        cells, seconds, counts = np.asarray(row.cells, dtype=np.int64)  # May be empty.
        dwell[cells] += seconds
        visits[cells] += counts
    tracks = sum(r.tracks for r in rows)
    observed = sum(r.observed_seconds for r in rows)
    too_few = 0 < tracks < get_settings().analytics_min_tracks
    return MovementOut(
        since=since,
        until=until,
        observed_seconds=observed,
        tracks=tracks,
        average=_average(sum(r.seconds for r in rows), observed),
        peak=max((r.peak for r in rows), default=0),
        columns=COLUMNS,
        rows=ROWS,
        dwell=[] if too_few else dwell.tolist(),
        visits=[] if too_few else visits.tolist(),
        too_few=too_few,
        hours=_hours(rows, zone),
        zones=_zones(rows, observed),
    )


def _average(seconds: int, observed: int) -> float | None:
    return round(seconds / observed, 3) if observed else None


def _hours(rows: Sequence[MovementTotal], zone: ZoneInfo) -> list[HourOut]:
    by_hour: dict[int, list[MovementTotal]] = defaultdict(list)
    for row in rows:
        by_hour[row.starts_at.astimezone(zone).hour].append(row)
    out = []
    for hour in range(24):
        own = by_hour[hour]
        observed = sum(r.observed_seconds for r in own)
        out.append(
            HourOut(
                hour=hour,
                average=_average(sum(r.seconds for r in own), observed),
                peak=max((r.peak for r in own), default=0),
                observed_seconds=observed,
            )
        )
    return out


def _zones(rows: Sequence[MovementTotal], observed: int) -> list[ZoneUseOut]:
    names: dict[str, str] = {}
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for row in sorted(rows, key=lambda r: r.starts_at):
        for key, zone in row.zones.items():
            names[key] = zone["name"]
            total = totals[key]
            total[0] += zone["seconds"]
            total[1] += zone["visits"]
            total[2] = max(total[2], zone["peak"])
    return [
        ZoneUseOut(
            zone_id=uuid.UUID(key),
            name=names[key],
            average=_average(seconds, observed) or 0.0,
            peak=peak,
            visits=visits,
            seconds_per_visit=round(seconds / visits, 1) if visits else None,
        )
        for key, (seconds, visits, peak) in sorted(totals.items(), key=lambda t: names[t[0]])
    ]
