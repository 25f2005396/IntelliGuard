"""Floor plans and movement statistics."""

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from app.rules import geometry
from app.schemas.common import ApiInput, ApiModel
from app.schemas.security import IncidentStatus, Severity

Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=80)]
AreaKind = Literal["restricted", "monitored", "other"]
Subject = Literal["person", "vehicle"]


class FloorPlanIn(ApiInput):
    name: Name
    level: int = Field(0, ge=-20, le=200)


class PlacementIn(ApiInput):
    camera_id: uuid.UUID
    x: Fraction
    y: Fraction
    direction: float = Field(0, ge=0, lt=360, allow_inf_nan=False)
    angle: float = Field(90, ge=10, le=360, allow_inf_nan=False)
    reach: float = Field(0.2, gt=0, le=1, allow_inf_nan=False)


class AreaIn(ApiInput):
    name: Name
    kind: AreaKind
    polygon: list[tuple[Fraction, Fraction]] = Field(min_length=3, max_length=20)
    zone_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _is_a_shape(self) -> Self:
        outline = tuple(self.polygon)
        if geometry.crosses_itself(outline):
            raise ValueError("The outline must not cross itself")
        if geometry.area(outline) < 0.0001:
            raise ValueError("The area is too small")
        return self


class LayoutIn(ApiInput):
    """Everything on the plan. Replaces what was there."""

    placements: list[PlacementIn] = Field(max_length=200)
    areas: list[AreaIn] = Field(max_length=200)

    @model_validator(mode="after")
    def _once_each(self) -> Self:
        cameras = [p.camera_id for p in self.placements]
        if len(set(cameras)) < len(cameras):
            raise ValueError("A camera can be placed only once")
        return self


class PlacementOut(ApiModel):
    camera_id: uuid.UUID
    x: float
    y: float
    direction: float
    angle: float
    reach: float


class AreaOut(ApiModel):
    id: uuid.UUID
    name: str
    kind: AreaKind
    polygon: list[tuple[float, float]]
    zone_id: uuid.UUID | None


class FloorPlanOut(ApiModel):
    id: uuid.UUID
    name: str
    level: int
    has_picture: bool
    width: int | None
    height: int | None
    updated_at: datetime
    placements: list[PlacementOut]
    areas: list[AreaOut]


class MapIncidentOut(ApiModel):
    """An open incident. `area_id` is set when an area of the plan belongs to its zone."""

    incident_id: uuid.UUID
    number: int
    title: str
    priority: Severity
    status: IncidentStatus
    camera_id: uuid.UUID
    area_id: uuid.UUID | None
    last_event_at: datetime


class MapEventOut(ApiModel):
    event_id: uuid.UUID
    incident_id: uuid.UUID | None
    summary: str
    severity: Severity
    camera_id: uuid.UUID
    area_id: uuid.UUID | None
    occurred_at: datetime


class MapStateOut(ApiModel):
    incidents: list[MapIncidentOut]
    # Of the last day, newest first.
    events: list[MapEventOut]


class HourOut(ApiModel):
    hour: int
    # None when the camera was not watching at that time of day.
    average: float | None
    peak: int
    observed_seconds: int


class ZoneUseOut(ApiModel):
    zone_id: uuid.UUID
    name: str
    average: float
    peak: int
    visits: int
    seconds_per_visit: float | None


class MovementOut(ApiModel):
    since: datetime
    until: datetime
    observed_seconds: int
    tracks: int
    average: float | None
    peak: int
    # Row by row from the top left. Empty when too few tracks would show single people.
    columns: int
    rows: int
    dwell: list[float]
    visits: list[int]
    too_few: bool
    hours: list[HourOut]
    zones: list[ZoneUseOut]


class HeatmapOut(ApiModel):
    camera_id: uuid.UUID
    subject: Subject
    min_tracks: int
    retention_days: int
    current: MovementOut
    # The period of the same length just before.
    previous: MovementOut | None
