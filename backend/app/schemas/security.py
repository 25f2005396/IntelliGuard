import uuid
from datetime import date as Date
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from app.rules.geometry import area, crosses_itself
from app.schemas.camera import ClassName, Name
from app.schemas.common import ApiInput, ApiModel

Severity = Literal["informational", "low", "medium", "high", "critical"]
ActivityKind = Literal[
    "fall",
    "running",
    "sudden_movement",
    "inactivity",
    "unattended_item",
    "item_removed",
]
EventType = (
    Literal["zone_entry", "loitering", "boundary_crossing", "anomaly", "camera_offline"]
    | ActivityKind
)
Verdict = Literal["valid", "false_positive", "needs_review", "missed"]
Importance = Literal["low", "normal", "high"]
IncidentStatus = Literal["new", "acknowledged", "investigating", "resolved", "false_positive"]
AlertStatus = Literal["new", "acknowledged", "resolved"]
Fraction = Annotated[float, Field(ge=0, le=1)]
Coordinates = tuple[Fraction, Fraction]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Weekday = Annotated[int, Field(ge=0, le=6)]


class WindowIn(ApiInput):
    """Local time. Runs past midnight when it ends before it starts; equal means the whole day."""

    days: list[Weekday] = Field(min_length=1, max_length=7, description="0 is Monday")
    start: Clock
    end: Clock


class ScheduleExceptionIn(ApiInput):
    date: Date
    name: str = Field("", max_length=80)
    active: bool = Field(description="Active all day, or not at all on that date")


class ScheduleIn(ApiInput):
    name: Name
    windows: list[WindowIn] = Field(max_length=20)
    exceptions: list[ScheduleExceptionIn] = Field(default=[], max_length=100)

    @model_validator(mode="after")
    def _can_ever_be_active(self) -> Self:
        if not self.windows and not any(e.active for e in self.exceptions):
            raise ValueError("Add at least one time window")
        if len({e.date for e in self.exceptions}) != len(self.exceptions):
            raise ValueError("Each date can have only one exception")
        return self


class ScheduleOut(ApiModel):
    id: uuid.UUID
    name: str
    windows: list[WindowIn]
    exceptions: list[ScheduleExceptionIn]


class _RuleIn(ApiInput):
    camera_id: uuid.UUID
    name: Name
    classes: list[ClassName] = Field(default=["person"], min_length=1, max_length=11)
    severity: Severity = "medium"
    is_enabled: bool = True
    schedule_mode: Literal["camera", "always", "own"] = "camera"
    schedule_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _schedule_fits_mode(self) -> Self:
        if (self.schedule_mode == "own") != (self.schedule_id is not None):
            raise ValueError("Choose a schedule, or another way to decide when the rule applies")
        return self


class ZoneIn(_RuleIn):
    kind: Literal["restricted", "monitored"] = "restricted"
    polygon: list[Coordinates] = Field(min_length=3, max_length=20)
    dwell_seconds: int | None = Field(None, ge=1, le=86_400)
    importance: Importance = "normal"

    @model_validator(mode="after")
    def _shape_and_purpose(self) -> Self:
        polygon = tuple(self.polygon)
        if crosses_itself(polygon):
            raise ValueError("The outline of the zone must not cross itself")
        if area(polygon) < 0.0005:
            raise ValueError("The zone is too small")
        if self.kind == "monitored" and self.dwell_seconds is None:
            raise ValueError("A monitored zone needs a time limit")
        return self


class ZoneOut(ApiModel):
    id: uuid.UUID
    camera_id: uuid.UUID
    name: str
    kind: str
    polygon: list[Coordinates]
    classes: list[str]
    severity: Severity
    dwell_seconds: int | None
    importance: Importance
    is_enabled: bool
    schedule_mode: str
    schedule_id: uuid.UUID | None


class BoundaryIn(_RuleIn):
    line: tuple[Coordinates, Coordinates]
    direction: Literal["both", "forward", "backward"] = Field(
        "both",
        description="Which crossings are reported. Forward is towards the right-hand side of "
        "someone who walks from the start of the line to its end.",
    )

    @model_validator(mode="after")
    def _has_length(self) -> Self:
        (x1, y1), (x2, y2) = self.line
        if (x2 - x1) ** 2 + (y2 - y1) ** 2 < 0.03**2:
            raise ValueError("The line is too short")
        return self


class BoundaryOut(ApiModel):
    id: uuid.UUID
    camera_id: uuid.UUID
    name: str
    line: tuple[Coordinates, Coordinates]
    direction: str
    classes: list[str]
    severity: Severity
    is_enabled: bool
    schedule_mode: str
    schedule_id: uuid.UUID | None


PEOPLE_KINDS = {"fall", "running", "sudden_movement", "inactivity"}
TIMED = {"running": 2, "inactivity": 60, "unattended_item": 60, "item_removed": 5}


class ActivityRuleIn(_RuleIn):
    kind: ActivityKind
    seconds: int | None = Field(None, ge=1, le=86_400, description="How long it must last")
    min_confidence: float = Field(0.0, ge=0, le=1)

    @model_validator(mode="after")
    def _fits_kind(self) -> Self:
        things = {"backpack", "handbag", "suitcase", "laptop", "phone"}
        if self.kind in PEOPLE_KINDS:
            self.classes = ["person"]
        elif not set(self.classes) <= things:
            raise ValueError("Choose bags, laptops or phones")
        self.seconds = (self.seconds or TIMED[self.kind]) if self.kind in TIMED else None
        if self.kind == "item_removed" and self.seconds and self.seconds > 15:
            raise ValueError("Use at most 15 seconds, because places are forgotten after that")
        if self.kind != "fall":
            self.min_confidence = 0.0
        return self


class ActivityRuleOut(ApiModel):
    id: uuid.UUID
    camera_id: uuid.UUID
    name: str
    kind: ActivityKind
    classes: list[str]
    severity: Severity
    seconds: int | None
    min_confidence: float
    is_enabled: bool
    schedule_mode: str
    schedule_id: uuid.UUID | None


class PersonOut(ApiModel):
    id: uuid.UUID
    username: str
    full_name: str


class EvidenceOut(ApiModel):
    id: uuid.UUID
    event_id: uuid.UUID
    kind: Literal["snapshot", "clip"]
    media_type: str
    size_bytes: int
    sha256: str
    width: int
    height: int
    starts_at: datetime
    ends_at: datetime
    created_at: datetime


class FeedbackOut(ApiModel):
    id: uuid.UUID
    event_id: uuid.UUID | None
    camera_id: uuid.UUID | None
    event_type: EventType
    occurred_at: datetime
    verdict: Verdict
    note: str
    author_label: str
    created_at: datetime


class EventOut(ApiModel):
    id: uuid.UUID
    type: EventType
    severity: Severity
    camera_id: uuid.UUID | None
    camera_name: str
    zone_id: uuid.UUID | None
    boundary_id: uuid.UUID | None
    activity_rule_id: uuid.UUID | None
    rule_name: str
    incident_id: uuid.UUID | None
    grouped_by: str | None
    # These four are empty for events about a camera itself.
    track_number: int | None
    class_name: str | None
    confidence: float | None
    model: str | None
    occurred_at: datetime
    ended_at: datetime | None
    end_reason: str | None
    summary: str
    details: dict[str, Any]
    evidence_status: str
    evidence_error: str | None
    feedback: FeedbackOut | None = None
    # Empty for people who may not view evidence.
    evidence: list[EvidenceOut] = Field(default_factory=list)


class EvidenceListOut(EvidenceOut):
    event_type: EventType
    event_summary: str
    severity: Severity
    camera_name: str
    incident_id: uuid.UUID | None


class AlertOut(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    incident_number: int
    camera_id: uuid.UUID | None
    camera_name: str
    title: str
    severity: Severity
    message: str
    status: AlertStatus
    created_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by: str | None
    resolved_at: datetime | None
    assignee: str | None


class AlertSummaryOut(BaseModel):
    """Unacknowledged alerts, worst first."""

    unacknowledged: int
    open_incidents: int
    newest: list[AlertOut]


class IncidentOut(ApiModel):
    id: uuid.UUID
    number: int
    title: str
    status: IncidentStatus
    priority: Severity
    priority_reason: str
    priority_score: int
    # What the score consists of: text and points.
    priority_factors: list[tuple[str, int]]
    # Set when a person decided on the priority.
    priority_set_by: str | None
    # Set when a person opened the incident.
    opened_by: str | None
    description: str
    camera_id: uuid.UUID | None
    camera_name: str
    first_event_at: datetime
    last_event_at: datetime
    assignee: PersonOut | None
    confirmed_at: datetime | None
    confirmed_by: PersonOut | None
    closed_at: datetime | None
    keep_evidence: bool
    event_count: int = 0


class ActivityOut(ApiModel):
    id: uuid.UUID
    kind: str
    text: str
    author_label: str
    created_at: datetime


class IncidentDetailOut(IncidentOut):
    # At most the newest 200, oldest first. event_count tells whether some are missing.
    events: list[EventOut]
    activity: list[ActivityOut]
    alerts: list[AlertOut]


Note = Annotated[str, Field(min_length=1, max_length=4000)]


class IncidentIn(ApiInput):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    priority: Severity
    camera_id: uuid.UUID | None = None
    occurred_at: AwareDatetime


class PriorityIn(ApiInput):
    """Null returns to the calculated priority."""

    priority: Severity | None


class StatusIn(ApiInput):
    status: Literal["acknowledged", "investigating", "resolved", "false_positive"]
    note: Note | None = None


class NoteIn(ApiInput):
    text: Note


class AssigneeIn(ApiInput):
    assignee_id: uuid.UUID | None


class KeepEvidenceIn(ApiInput):
    keep: bool


class EmailPreferenceIn(ApiInput):
    email_alerts_from: Severity | None
