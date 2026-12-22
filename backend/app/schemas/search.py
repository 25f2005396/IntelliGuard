"""Searching in plain language, and the analysis of one incident."""

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from app.schemas.camera import ClassName
from app.schemas.common import ApiInput
from app.schemas.security import Clock, EventOut, EventType, IncidentOut, Severity, Weekday

Text = Annotated[str, Field(min_length=1, max_length=80)]
Found = Literal["new", "acknowledged", "investigating", "resolved", "false_positive"]


class SearchFilters(ApiInput):
    """All that a search can do. Text becomes this, and nothing else reaches the database."""

    target: Literal["events", "incidents", "cameras"] = "events"
    camera_ids: list[uuid.UUID] = Field(default=[], max_length=50)
    # Names of zones, boundaries and other rules.
    rule_names: list[Text] = Field(default=[], max_length=20)
    event_types: list[EventType] = Field(default=[], max_length=20)
    severities: list[Severity] = Field(default=[], max_length=5)
    statuses: list[Found] = Field(default=[], max_length=5)
    evidence: Literal["any", "clip", "snapshot", "missing"] | None = None
    objects: list[ClassName] = Field(default=[], max_length=11)
    track_number: int | None = Field(None, ge=1)
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None
    # Every day between these local times. Runs past midnight when it ends before it starts.
    hours: tuple[Clock, Clock] | None = None
    weekdays: list[Weekday] = Field(default=[], max_length=7)
    # Looked for in descriptions.
    words: list[Text] = Field(default=[], max_length=10)

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.since and self.until and self.since >= self.until:
            raise ValueError("The start must be before the end")
        return self


class SearchIn(ApiInput):
    """Either text, or filters that came from an earlier answer."""

    text: str = Field("", max_length=300)
    filters: SearchFilters | None = None
    page: int = Field(1, ge=1, le=100_000)
    page_size: int = Field(25, ge=1, le=100)

    @model_validator(mode="after")
    def _one_of_both(self) -> Self:
        if not self.text and self.filters is None:
            raise ValueError("Enter what you are looking for")
        return self


class UnderstoodOut(BaseModel):
    """One filter in words. `field` is what to clear to remove it."""

    field: str
    text: str


class CameraHitOut(BaseModel):
    camera_id: uuid.UUID | None
    camera_name: str
    events: int
    last_event_at: datetime


class SearchOut(BaseModel):
    filters: SearchFilters
    understood: list[UnderstoodOut]
    # What could not be understood. Nothing is searched while there are any.
    problems: list[str]
    total: int
    # More records match than are looked through, so older ones are missing.
    is_limited: bool = False
    page: int
    page_size: int
    events: list[EventOut] = []
    incidents: list[IncidentOut] = []
    cameras: list[CameraHitOut] = []


# The analysis of an incident


class SourceOut(BaseModel):
    kind: Literal["event", "evidence", "incident", "track", "camera", "action", "movement"]
    id: str
    label: str
    at: datetime | None = None


class StatementOut(BaseModel):
    text: str
    # What was recorded, or what the software concludes from it.
    basis: Literal["fact", "interpretation"] = "fact"
    # A statement without a source cannot be made.
    sources: list[SourceOut] = Field(min_length=1)


class TimelineOut(BaseModel):
    at: datetime
    kind: Literal["event", "end", "alert", "person"]
    text: str
    source: SourceOut


class CameraFactsOut(BaseModel):
    camera_id: uuid.UUID | None
    name: str
    source_type: str | None
    events: int
    # Interruptions while the incident went on.
    interruptions: list[StatementOut]


class RelatedOut(BaseModel):
    incident_id: uuid.UUID
    number: int
    title: str
    status: Found
    priority: Severity
    last_event_at: datetime
    reason: str


class EvidenceRefOut(BaseModel):
    evidence_id: uuid.UUID
    event_id: uuid.UUID
    kind: Literal["snapshot", "clip"]
    starts_at: datetime
    ends_at: datetime
    sha256: str


class AnalysisOut(BaseModel):
    incident_id: uuid.UUID
    number: int
    title: str
    generated_at: datetime
    summary: list[StatementOut]
    timeline: list[TimelineOut]
    cameras: list[CameraFactsOut]
    observations: list[StatementOut]
    rules: list[StatementOut]
    confidence: list[StatementOut]
    interpretations: list[StatementOut]
    related: list[RelatedOut]
    # None when the role may not see evidence.
    evidence: list[EvidenceRefOut] | None
    review_steps: list[StatementOut]
    limitations: list[str]
