from datetime import datetime
from typing import Annotated

from fastapi import Query
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict


def _within_reach(value: datetime) -> datetime:
    if not 1970 <= value.year <= 9000:
        raise ValueError("Use a date between the years 1970 and 9000")
    return value


# For every time that comes from outside. Dates at the ends of the calendar overflow when they
# are converted to UTC or when a length of time is added.
Moment = Annotated[AwareDatetime, AfterValidator(_within_reach)]


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ApiInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class PageParams(BaseModel):
    page: int = 1
    page_size: int = 25

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PageParams:
    return PageParams(page=page, page_size=page_size)
