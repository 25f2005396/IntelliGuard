"""Possible movements between cameras, and enrolled people."""

import uuid
from typing import Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from app.schemas.common import ApiInput, ApiModel

Review = Literal["possible", "confirmed", "rejected"]


class CameraLinkIn(ApiInput):
    from_camera_id: uuid.UUID
    to_camera_id: uuid.UUID
    min_seconds: int = Field(0, ge=0, le=3600)
    max_seconds: int = Field(60, ge=1, le=7200)
    both_ways: bool = True

    @model_validator(mode="after")
    def _makes_sense(self) -> Self:
        if self.from_camera_id == self.to_camera_id:
            raise ValueError("Choose two different cameras")
        if self.max_seconds <= self.min_seconds:
            raise ValueError("The longest time must be more than the shortest")
        return self


class CameraLinkOut(ApiModel):
    id: uuid.UUID
    from_camera_id: uuid.UUID
    to_camera_id: uuid.UUID
    min_seconds: int
    max_seconds: int
    both_ways: bool


class AssociationOut(ApiModel):
    """A suggestion. The score says how alike two observations are, not how likely it is."""

    id: uuid.UUID
    from_camera_id: uuid.UUID
    from_camera: str
    from_number: int
    left_at: AwareDatetime
    to_camera_id: uuid.UUID
    to_camera: str
    to_number: int
    appeared_at: AwareDatetime
    colour_score: float
    time_score: float
    score: float
    status: Review
    reviewed_at: AwareDatetime | None
    reviewed_by: str | None


class ReviewIn(ApiInput):
    status: Review


class IdentityIn(ApiInput):
    name: str = Field(min_length=1, max_length=120)
    reference: str = Field("", max_length=80)
    consent_given: Literal[True] = Field(description="The person agreed to be recognised")
    consent_note: str = Field(min_length=3, max_length=400)
    consent_at: AwareDatetime
    expires_at: AwareDatetime
    is_active: bool = True


class IdentityOut(ApiModel):
    id: uuid.UUID
    name: str
    reference: str
    consent_note: str
    consent_at: AwareDatetime
    expires_at: AwareDatetime
    is_active: bool
    created_at: AwareDatetime
    portraits: int = 0


class SightingOut(ApiModel):
    id: uuid.UUID
    identity_id: uuid.UUID
    identity_name: str
    camera_id: uuid.UUID
    camera_name: str
    track_number: int
    seen_at: AwareDatetime
    similarity: float
    status: Review
    reviewed_at: AwareDatetime | None
    reviewed_by: str | None
