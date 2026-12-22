"""Numbers for the command center, analytics and reports."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.camera import CameraStatus
from app.schemas.security import EventType, Severity


class CamerasNow(BaseModel):
    total: int
    enabled: int
    online: int
    # Switched on, but not delivering pictures.
    not_connected: int


class IncidentsNow(BaseModel):
    open: int
    critical: int
    by_priority: dict[Severity, int]


class EventsToday(BaseModel):
    today: int
    # Until the same time of day.
    yesterday: int
    by_severity: dict[Severity, int]
    # The last 24 hours, oldest first.
    hours: list[int]
    hours_from: datetime


class OverviewOut(BaseModel):
    at: datetime
    cameras: CamerasNow
    # Share of the last 24 hours in which the cameras that were switched on delivered pictures.
    availability: float | None
    people: dict[str, int]
    # None for those who may not see incidents.
    incidents: IncidentsNow | None
    events: EventsToday | None


class PointOut(BaseModel):
    at: datetime
    by_severity: dict[Severity, int]


class CountOut(BaseModel):
    name: str
    count: int
    before: int


class IncidentTotals(BaseModel):
    opened: int
    closed: int
    false_positive: int
    still_open: int
    minutes_to_acknowledge: float | None
    minutes_to_close: float | None


class EventAnalyticsOut(BaseModel):
    since: datetime
    until: datetime
    bucket: Literal["hour", "day"]
    total: int
    # The same length of time before `since`.
    before: int
    points: list[PointOut]
    by_severity: dict[Severity, int]
    by_type: dict[EventType, int]
    by_hour: list[int]
    by_camera: list[CountOut]
    by_rule: list[CountOut]
    incidents: IncidentTotals


class CameraAnalyticsOut(BaseModel):
    camera_id: uuid.UUID
    name: str
    location: str
    status: CameraStatus
    events: int
    # Of the time in which it was switched on. None when it never was.
    availability: float | None
    watched_seconds: float
    outages: int
    longest_outage_seconds: float
    average_fps: float | None
    average_latency_ms: float | None


class CamerasAnalyticsOut(BaseModel):
    since: datetime
    until: datetime
    # Connection history is not kept any longer than this.
    history_from: datetime
    cameras: list[CameraAnalyticsOut]


class ReportOut(BaseModel):
    organization: str
    timezone: str
    created_at: datetime
    created_by: str
    events: EventAnalyticsOut
    cameras: CamerasAnalyticsOut
