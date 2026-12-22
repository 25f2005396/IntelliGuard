"""Statistics and reports."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from app.api.deps import AppRuntime, Db, requires
from app.core.permissions import Perm
from app.schemas.analytics import (
    CamerasAnalyticsOut,
    EventAnalyticsOut,
    OverviewOut,
    ReportOut,
)
from app.services import analytics_service
from app.services.context import Actor

router = APIRouter(tags=["analytics"])
Analyst = Annotated[Actor, Depends(requires(Perm.ANALYTICS_VIEW))]
# Numbers about events are for those who may see events.
Insider = Annotated[Actor, Depends(requires(Perm.ANALYTICS_VIEW, Perm.INCIDENTS_VIEW))]


@router.get("/analytics/overview")
def overview(actor: Analyst, db: Db, runtime: AppRuntime) -> OverviewOut:
    return analytics_service.overview(db, actor, runtime)


@router.get("/analytics/events")
def events(
    _: Insider,
    db: Db,
    since: AwareDatetime,
    until: AwareDatetime,
    camera_id: uuid.UUID | None = None,
) -> EventAnalyticsOut:
    return analytics_service.events(db, since, until, camera_id)


@router.get("/analytics/cameras")
def cameras(
    actor: Analyst, db: Db, runtime: AppRuntime, since: AwareDatetime, until: AwareDatetime
) -> CamerasAnalyticsOut:
    """How reliably each camera delivered pictures."""
    actor.require(Perm.CAMERAS_VIEW)
    return analytics_service.cameras(
        db, since, until, runtime, with_events=Perm.INCIDENTS_VIEW in actor.permissions
    )


@router.get("/reports/summary")
def report(
    actor: Insider, db: Db, runtime: AppRuntime, since: AwareDatetime, until: AwareDatetime
) -> ReportOut:
    actor.require(Perm.CAMERAS_VIEW)
    return analytics_service.report(db, actor, since, until, runtime)


@router.get("/reports/export")
def export(
    actor: Insider,
    db: Db,
    runtime: AppRuntime,
    since: AwareDatetime,
    until: AwareDatetime,
    table: Annotated[Literal["events", "incidents", "cameras"], Query()],
) -> Response:
    actor.require(Perm.CAMERAS_VIEW)
    return Response(
        analytics_service.export(db, actor, table, since, until, runtime),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{table}.csv"',
            "Cache-Control": "private, no-store",
        },
    )
