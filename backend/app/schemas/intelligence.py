"""Correlation rules, relationships, anomalies and feedback."""

import uuid
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from app.schemas.common import ApiInput, ApiModel, Moment
from app.schemas.security import EventType, Severity

Scope = Literal["same_object", "same_camera", "linked_cameras"]
# Without an object there is nothing that two events could have in common.
WITHOUT_OBJECT = {"camera_offline"}


class CorrelationRuleIn(ApiInput):
    name: str = Field(min_length=1, max_length=80)
    event_types: list[EventType] = Field(min_length=2, max_length=5)
    scope: Scope = "same_object"
    window_seconds: int = Field(300, ge=1, le=86_400)
    in_order: bool = False
    severity: Severity | None = None
    is_enabled: bool = True

    @model_validator(mode="after")
    def _makes_sense(self) -> Self:
        if len(set(self.event_types)) != len(self.event_types):
            raise ValueError("Choose each kind of event once")
        if self.scope == "same_object" and WITHOUT_OBJECT & set(self.event_types):
            raise ValueError("Camera events have no object. Choose the same camera instead")
        return self


class CorrelationRuleOut(ApiModel):
    id: uuid.UUID
    name: str
    event_types: list[EventType]
    scope: Scope
    window_seconds: int
    in_order: bool
    severity: Severity | None
    is_enabled: bool


class RelationshipOut(ApiModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    source_event_id: uuid.UUID
    target_event_id: uuid.UUID
    kind: Literal["same_object", "same_camera", "repeat", "combination"]
    rule_name: str | None
    severity: Severity | None
    reason: str
    created_at: AwareDatetime


class AnomalySettingsIn(ApiInput):
    is_enabled: bool
    allowed_rate: float = Field(ge=0.001, le=0.2)
    severity: Severity


class CalibrateIn(ApiInput):
    # Movement before this moment is left out, for example because the camera was moved.
    since: AwareDatetime | None = None


class AnomalyCameraOut(ApiModel):
    camera_id: uuid.UUID
    camera_name: str
    state: Literal["calibrating", "active", "off"]
    is_enabled: bool
    allowed_rate: float
    severity: Severity
    collected: int
    needed: int
    calibrated_at: AwareDatetime | None
    calibrated_by: str | None
    covers_from: AwareDatetime | None
    covers_until: AwareDatetime | None
    sample_count: int | None
    # Share of held-back normal movement that would have been reported.
    flagged_rate: float | None
    judged: int
    reported: int
    reviewed_valid: int
    reviewed_false: int


Text = Annotated[str, Field(max_length=1000)]


class FeedbackIn(ApiInput):
    verdict: Literal["valid", "false_positive", "needs_review"]
    note: Text = ""


class MissedIn(ApiInput):
    """Something that should have been reported but was not."""

    camera_id: uuid.UUID
    event_type: EventType
    occurred_at: Moment
    note: Text = ""
