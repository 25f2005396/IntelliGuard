"""How events relate, what is unusual, and what operators think of the results."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime

from app.api.deps import AppRuntime, Db, Paging, requires
from app.core.permissions import Perm
from app.schemas.common import Page
from app.schemas.intelligence import (
    AnomalyCameraOut,
    AnomalySettingsIn,
    CalibrateIn,
    CorrelationRuleIn,
    CorrelationRuleOut,
    FeedbackIn,
    MissedIn,
    RelationshipOut,
)
from app.schemas.search import AnalysisOut, SearchIn, SearchOut
from app.schemas.security import EventType, FeedbackOut, Verdict
from app.services import (
    anomaly_service,
    correlation_service,
    feedback_service,
    investigation_service,
    search_service,
)
from app.services.context import Actor

router = APIRouter(tags=["intelligence"])
Viewer = Annotated[Actor, Depends(requires(Perm.INCIDENTS_VIEW))]
Handler = Annotated[Actor, Depends(requires(Perm.INCIDENTS_MANAGE))]
Manager = Annotated[Actor, Depends(requires(Perm.ZONES_MANAGE))]


@router.get("/intelligence/correlations")
def list_relationships(
    _: Viewer, db: Db, paging: Paging, incident_id: uuid.UUID | None = None
) -> Page[RelationshipOut]:
    """Which events were related to each other, and why."""
    rows, total = correlation_service.relationships(db, paging, incident_id)
    items = [RelationshipOut.model_validate(r) for r in rows]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("/intelligence/search")
def search(data: SearchIn, actor: Viewer, db: Db) -> SearchOut:
    """Turns a question into filters, says which, and returns only stored records that match."""
    return search_service.search(db, actor, data)


@router.get("/intelligence/incidents/{incident_id}/analysis")
def analyse_incident(incident_id: uuid.UUID, actor: Viewer, db: Db) -> AnalysisOut:
    """What is known about an incident. Each statement names the records it comes from."""
    return investigation_service.analyse(db, actor, incident_id)


@router.get("/correlation-rules")
def list_correlation_rules(_: Viewer, db: Db) -> list[CorrelationRuleOut]:
    return [CorrelationRuleOut.model_validate(r) for r in correlation_service.list_rules(db)]


@router.post("/correlation-rules", status_code=201)
def create_correlation_rule(data: CorrelationRuleIn, actor: Manager, db: Db) -> CorrelationRuleOut:
    return CorrelationRuleOut.model_validate(correlation_service.save_rule(db, actor, data))


@router.put("/correlation-rules/{rule_id}")
def update_correlation_rule(
    rule_id: uuid.UUID, data: CorrelationRuleIn, actor: Manager, db: Db
) -> CorrelationRuleOut:
    rule = correlation_service.save_rule(db, actor, data, rule_id)
    return CorrelationRuleOut.model_validate(rule)


@router.delete("/correlation-rules/{rule_id}", status_code=204)
def delete_correlation_rule(rule_id: uuid.UUID, actor: Manager, db: Db) -> None:
    correlation_service.delete_rule(db, actor, rule_id)


@router.get("/analytics/anomalies")
def list_anomaly_cameras(_: Viewer, db: Db) -> list[AnomalyCameraOut]:
    """For each camera, whether unusual movement can be found yet and how well that works."""
    return anomaly_service.list_cameras(db)


@router.put("/analytics/anomalies/{camera_id}")
def save_anomaly_settings(
    camera_id: uuid.UUID, data: AnomalySettingsIn, actor: Manager, db: Db
) -> AnomalyCameraOut:
    return anomaly_service.save_settings(db, actor, camera_id, data)


@router.post("/analytics/anomalies/{camera_id}/calibrate")
def calibrate(camera_id: uuid.UUID, data: CalibrateIn, actor: Manager, db: Db) -> AnomalyCameraOut:
    """Declare the movement recorded so far to be normal for this camera."""
    return anomaly_service.calibrate(db, actor, camera_id, data.since)


@router.put("/events/{event_id}/feedback")
def judge_event(
    event_id: uuid.UUID, data: FeedbackIn, actor: Handler, db: Db, runtime: AppRuntime
) -> FeedbackOut:
    row = feedback_service.judge(db, actor, event_id, data)
    runtime.security.event_changed(event_id)
    return FeedbackOut.model_validate(row)


@router.get("/feedback")
def list_feedback(
    _: Viewer,
    db: Db,
    paging: Paging,
    verdict: Verdict | None = None,
    event_type: EventType | None = None,
    camera_id: uuid.UUID | None = None,
    since: AwareDatetime | None = None,
) -> Page[FeedbackOut]:
    rows, total = feedback_service.list_feedback(
        db, paging, verdict=verdict, event_type=event_type, camera_id=camera_id, since=since
    )
    items = [FeedbackOut.model_validate(r) for r in rows]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("/feedback/missed", status_code=201)
def report_missed(data: MissedIn, actor: Handler, db: Db) -> FeedbackOut:
    """Something that should have been reported but was not."""
    return FeedbackOut.model_validate(feedback_service.report_missed(db, actor, data))
