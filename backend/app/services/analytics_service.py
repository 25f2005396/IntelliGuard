"""Adds up events, incidents and connections. Every number comes from stored records."""

import statistics
import uuid
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Invalid
from app.core.permissions import Perm
from app.database.base import utcnow
from app.models import Alert, Camera, CameraHealth, DetectionEvent, Incident
from app.models.security import SEVERITIES
from app.schemas.analytics import (
    CameraAnalyticsOut,
    CamerasAnalyticsOut,
    CamerasNow,
    CountOut,
    EventAnalyticsOut,
    EventsToday,
    IncidentsNow,
    IncidentTotals,
    OverviewOut,
    PointOut,
    ReportOut,
)
from app.services import audit_service, settings_service
from app.services.context import Actor
from app.services.research_service import to_csv
from app.services.runtime import Runtime

OPEN = ("new", "acknowledged", "investigating")
CLOSED = ("resolved", "false_positive")
MAX_PERIOD = timedelta(days=366)
# A reading a minute is stored. After a longer gap, nothing is known: the server was off.
KNOWN_FOR = 150.0
WATCHING = "online"
TRYING = ("connecting", "reconnecting")
HOUR = timedelta(hours=1)


def overview(db: Session, actor: Actor, runtime: Runtime) -> OverviewOut:
    now = utcnow()
    zone = ZoneInfo(settings_service.get_all(db).timezone)
    enabled = {str(i) for i in db.scalars(select(Camera.id).where(Camera.is_enabled))}
    states = {s.camera_id: s.status for s in runtime.supervisor.statuses()}
    online = sum(states.get(i) == "online" for i in enabled)
    ended = sum(states.get(i) == "ended" for i in enabled)
    result = OverviewOut(
        at=now,
        cameras=CamerasNow(
            total=db.scalar(select(func.count(Camera.id))) or 0,
            enabled=len(enabled),
            online=online,
            not_connected=len(enabled) - online - ended,
        ),
        availability=_together(_connections(db, now - timedelta(hours=24), now)),
        people=runtime.people(),
        incidents=None,
        events=None,
    )
    if Perm.INCIDENTS_VIEW not in actor.permissions:
        return result
    counts: dict[str, int] = {
        priority: number
        for priority, number in db.execute(
            select(Incident.priority, func.count())
            .where(Incident.status.in_(OPEN))
            .group_by(Incident.priority)
        )
    }
    result.incidents = IncidentsNow(
        open=sum(counts.values()),
        critical=counts.get("critical", 0),
        by_priority=_severities(counts),
    )
    midnight = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    hours_from = now.replace(minute=0, second=0, microsecond=0) - 23 * HOUR
    # Calendar days, so this is right when the clocks change too.
    yesterday = midnight - timedelta(days=1)
    rows = db.execute(
        select(DetectionEvent.occurred_at, DetectionEvent.severity).where(
            DetectionEvent.occurred_at >= min(yesterday, hours_from)
        )
    ).all()
    today = [severity for at, severity in rows if at >= midnight]
    hours = Counter((at - hours_from) // HOUR for at, _ in rows if at >= hours_from)
    result.events = EventsToday(
        today=len(today),
        yesterday=sum(yesterday <= at < now - timedelta(days=1) for at, _ in rows),
        by_severity=_severities(Counter(today)),
        hours=[hours[i] for i in range(24)],
        hours_from=hours_from,
    )
    return result


def _severities(counts: dict[str, int] | Counter[str]) -> dict[Any, int]:
    return {s: counts.get(s, 0) for s in reversed(SEVERITIES)}


def check_period(since: datetime, until: datetime) -> None:
    if not since < until or until - since > MAX_PERIOD:
        raise Invalid("Choose a period of at most a year.", details={"field": "since"})


def events(
    db: Session, since: datetime, until: datetime, camera_id: uuid.UUID | None = None
) -> EventAnalyticsOut:
    check_period(since, until)
    zone = ZoneInfo(settings_service.get_all(db).timezone)
    # Hours stay readable for two days.
    hourly = until - since <= timedelta(hours=49)
    E = DetectionEvent
    mine = [E.camera_id == camera_id] if camera_id else []
    rows = db.execute(
        select(E.occurred_at, E.severity, E.type, E.camera_name, E.rule_name).where(
            E.occurred_at >= since, E.occurred_at < until, *mine
        )
    ).all()
    earlier = db.execute(
        select(E.camera_name, E.rule_name, func.count())
        .where(E.occurred_at >= since - (until - since), E.occurred_at < since, *mine)
        .group_by(E.camera_name, E.rule_name)
    ).all()
    starts = _starts(since, until, zone, hourly)
    points: list[Counter[str]] = [Counter() for _ in starts]
    by_hour = [0] * 24
    for at, severity, *_ in rows:
        points[bisect_right(starts, at) - 1][severity] += 1
        by_hour[at.astimezone(zone).hour] += 1

    def ranked(column: int, before: Iterable[tuple[str, int]]) -> list[CountOut]:
        now, then = Counter(r[column] for r in rows), Counter[str]()
        for name, number in before:
            then[name] += number
        return [CountOut(name=n, count=c, before=then[n]) for n, c in now.most_common(10)]

    return EventAnalyticsOut(
        since=since,
        until=until,
        bucket="hour" if hourly else "day",
        total=len(rows),
        before=sum(n for *_, n in earlier),
        points=[
            PointOut(at=at, by_severity=_severities(c))
            for at, c in zip(starts, points, strict=True)
        ],
        by_severity=_severities(Counter(r[1] for r in rows)),
        by_type=dict(Counter(r[2] for r in rows).most_common()),
        by_hour=by_hour,
        by_camera=ranked(3, ((c, n) for c, _, n in earlier)),
        by_rule=ranked(4, ((r, n) for _, r, n in earlier)),
        incidents=_incidents(db, since, until, camera_id),
    )


def _starts(since: datetime, until: datetime, zone: ZoneInfo, hourly: bool) -> list[datetime]:
    """Beginnings of the hours or local days. The first one may be cut."""
    starts, at = [since], since.astimezone(zone)
    while True:
        if hourly:
            at = (at.astimezone(since.tzinfo) + HOUR).astimezone(zone)
            at = at.replace(minute=0, second=0, microsecond=0)
        else:
            at = (at + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        if at >= until:
            return starts
        starts.append(at.astimezone(since.tzinfo))


def _incidents(
    db: Session, since: datetime, until: datetime, camera_id: uuid.UUID | None
) -> IncidentTotals:
    mine = [Incident.camera_id == camera_id] if camera_id else []
    opened = db.execute(
        select(Incident.id, Incident.status, Incident.created_at, Incident.closed_at).where(
            Incident.created_at >= since, Incident.created_at < until, *mine
        )
    ).all()
    closed = [r for r in opened if r.status in CLOSED and r.closed_at]
    waits = db.execute(
        select(func.min(Alert.created_at), func.min(Alert.acknowledged_at))
        .join(Incident)
        .where(Incident.created_at >= since, Incident.created_at < until, *mine)
        .group_by(Alert.incident_id)
    ).all()
    return IncidentTotals(
        opened=len(opened),
        closed=len(closed),
        false_positive=sum(r.status == "false_positive" for r in opened),
        still_open=sum(r.status in OPEN for r in opened),
        minutes_to_acknowledge=_median_minutes((a, b) for a, b in waits if b),
        minutes_to_close=_median_minutes((r.created_at, r.closed_at) for r in closed),
    )


def _median_minutes(spans: Iterable[tuple[datetime, datetime]]) -> float | None:
    minutes = [(b - a).total_seconds() / 60 for a, b in spans]
    return round(statistics.median(minutes), 1) if minutes else None


class _Connection:
    """Adds up the readings of one camera."""

    def __init__(self) -> None:
        self.watched = self.away = self.longest = 0.0
        self.outages = 0
        self.fps: list[float] = []
        self.latency: list[float] = []

    def add(self, rows: list[Any], until: datetime) -> None:
        current = 0.0
        ends = [*(r.observed_at for r in rows[1:]), until]
        for row, end in zip(rows, ends, strict=True):
            seconds = min((end - row.observed_at).total_seconds(), KNOWN_FOR)
            if row.status in TRYING and not (row.status == "connecting" and not current):
                self.away += seconds
                self.outages += current == 0
                current += seconds
                self.longest = max(self.longest, current)
                continue
            current = 0.0
            if row.status == WATCHING:
                self.watched += seconds
                if row.processed_fps is not None:
                    self.fps.append(row.processed_fps)
                if row.latency_ms is not None:
                    self.latency.append(row.latency_ms)

    @property
    def availability(self) -> float | None:
        total = self.watched + self.away
        return self.watched / total if total else None


def _connections(db: Session, since: datetime, until: datetime) -> dict[uuid.UUID, _Connection]:
    H = CameraHealth
    rows = db.execute(
        select(H.camera_id, H.observed_at, H.status, H.processed_fps, H.latency_ms)
        .where(H.observed_at >= since, H.observed_at < until)
        .order_by(H.camera_id, H.observed_at)
    ).all()
    found: dict[uuid.UUID, _Connection] = {}
    edges = [0, *(i for i, (a, b) in enumerate(pairwise(rows), 1) if a[0] != b[0]), len(rows)]
    for start, end in pairwise(edges):
        if start < end:
            found[rows[start].camera_id] = connection = _Connection()
            connection.add(list(rows[start:end]), until)
    return found


def _together(connections: dict[uuid.UUID, _Connection]) -> float | None:
    watched = sum(c.watched for c in connections.values())
    total = watched + sum(c.away for c in connections.values())
    return watched / total if total else None


def cameras(
    db: Session, since: datetime, until: datetime, runtime: Runtime, with_events: bool = True
) -> CamerasAnalyticsOut:
    check_period(since, until)
    history_from = max(since, utcnow() - timedelta(days=get_settings().health_retention_days))
    known = _connections(db, history_from, until)
    E = DetectionEvent
    counts: dict[uuid.UUID | None, int] = {}
    if with_events:
        for camera_id, number in db.execute(
            select(E.camera_id, func.count())
            .where(E.occurred_at >= since, E.occurred_at < until)
            .group_by(E.camera_id)
        ):
            counts[camera_id] = number
    out = []
    for camera in db.scalars(select(Camera).order_by(Camera.name)):
        c = known.get(camera.id, _Connection())
        out.append(
            CameraAnalyticsOut(
                camera_id=camera.id,
                name=camera.name,
                location=camera.location,
                status=runtime.supervisor.status_of(str(camera.id)),
                events=counts.get(camera.id, 0),
                availability=c.availability,
                watched_seconds=c.watched,
                outages=c.outages,
                longest_outage_seconds=c.longest,
                average_fps=round(statistics.fmean(c.fps), 1) if c.fps else None,
                average_latency_ms=round(statistics.fmean(c.latency), 1) if c.latency else None,
            )
        )
    return CamerasAnalyticsOut(
        since=since, until=until, history_from=min(history_from, until), cameras=out
    )


def report(
    db: Session, actor: Actor, since: datetime, until: datetime, runtime: Runtime
) -> ReportOut:
    settings = settings_service.get_all(db)
    return ReportOut(
        organization=settings.organization_name,
        timezone=settings.timezone,
        created_at=utcnow(),
        created_by=actor.user.full_name,
        events=events(db, since, until),
        cameras=cameras(db, since, until, runtime),
    )


def export(
    db: Session, actor: Actor, table: str, since: datetime, until: datetime, runtime: Runtime
) -> str:
    """A table as CSV. Times are in UTC."""
    check_period(since, until)
    rows: list[dict[str, Any]]
    if table == "events":
        E = DetectionEvent
        columns = {
            "occurred_at": E.occurred_at,
            "ended_at": E.ended_at,
            "type": E.type,
            "severity": E.severity,
            "camera": E.camera_name,
            "rule": E.rule_name,
            "object": E.class_name,
            "confidence": E.confidence,
            "summary": E.summary,
            "incident": Incident.number,
        }
        found = db.execute(
            select(*columns.values())
            .outerjoin(Incident, Incident.id == E.incident_id)
            .where(E.occurred_at >= since, E.occurred_at < until)
            .order_by(E.occurred_at)
        )
        rows = [dict(zip(columns, map(_text, r), strict=True)) for r in found]
    elif table == "incidents":
        columns = {
            "number": Incident.number,
            "title": Incident.title,
            "status": Incident.status,
            "priority": Incident.priority,
            "camera": Incident.camera_name,
            "opened_at": Incident.created_at,
            "confirmed_at": Incident.confirmed_at,
            "closed_at": Incident.closed_at,
            "priority_reason": Incident.priority_reason,
        }
        found = db.execute(
            select(*columns.values())
            .where(Incident.created_at >= since, Incident.created_at < until)
            .order_by(Incident.created_at)
        )
        rows = [dict(zip(columns, map(_text, r), strict=True)) for r in found]
    else:
        rows = [
            c.model_dump(exclude={"status", "camera_id"})
            for c in cameras(db, since, until, runtime).cameras
        ]
    audit_service.record_by(
        db, actor, "reports.export", table=table, since=_text(since), until=_text(until)
    )
    db.commit()
    return to_csv(rows)


def _text(value: Any) -> Any:
    return value.isoformat(timespec="seconds") if isinstance(value, datetime) else value
