"""Events, alerts, incidents and their evidence."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from pydantic import AwareDatetime

from app.api.deps import AppRuntime, Db, Paging, requires
from app.core.permissions import Perm
from app.models import DetectionEvent
from app.schemas.common import Page, PageParams
from app.schemas.security import (
    ActivityOut,
    AlertOut,
    AlertStatus,
    AlertSummaryOut,
    AssigneeIn,
    EventOut,
    EventType,
    EvidenceListOut,
    EvidenceOut,
    IncidentDetailOut,
    IncidentIn,
    IncidentOut,
    IncidentStatus,
    KeepEvidenceIn,
    NoteIn,
    PersonOut,
    PriorityIn,
    Severity,
    StatusIn,
)
from app.services import evidence_service, incident_service
from app.services.context import Actor

router = APIRouter(tags=["incidents"])
Viewer = Annotated[Actor, Depends(requires(Perm.INCIDENTS_VIEW))]
Handler = Annotated[Actor, Depends(requires(Perm.INCIDENTS_MANAGE))]
EvidenceViewer = Annotated[Actor, Depends(requires(Perm.EVIDENCE_VIEW))]
EvidenceManager = Annotated[Actor, Depends(requires(Perm.EVIDENCE_MANAGE))]
# No copies outside the server's control.
PRIVATE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _event_out(event: DetectionEvent, actor: Actor) -> EventOut:
    result = EventOut.model_validate(event)
    return (
        result
        if Perm.EVIDENCE_VIEW in actor.permissions
        else result.model_copy(update={"evidence": []})
    )


def _detail(db: Db, actor: Actor, incident_id: uuid.UUID) -> IncidentDetailOut:
    db.expire_all()
    incident = incident_service.get_incident(db, incident_id)
    (summary,) = incident_service.with_counts(db, [incident])
    alerts, _ = incident_service.list_alerts(db, PageParams(page_size=100), incident_id=incident_id)
    return IncidentDetailOut(
        **summary.model_dump(),
        events=[_event_out(e, actor) for e in incident_service.events_of(db, incident_id)],
        activity=[
            ActivityOut.model_validate(a) for a in incident_service.activity_of(db, incident_id)
        ],
        alerts=alerts,
    )


# Events


@router.get("/events")
def list_events(
    actor: Viewer,
    db: Db,
    paging: Paging,
    camera_id: uuid.UUID | None = None,
    type: EventType | None = None,
    severity: Severity | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> Page[EventOut]:
    rows, total = incident_service.list_events(
        db, paging, camera_id=camera_id, kind=type, severity=severity, since=since, until=until
    )
    return Page(
        items=[_event_out(e, actor) for e in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/events/{event_id}")
def get_event(event_id: uuid.UUID, actor: Viewer, db: Db) -> EventOut:
    return _event_out(incident_service.get_event(db, event_id), actor)


# Alerts


@router.get("/alerts")
def list_alerts(
    _: Viewer,
    db: Db,
    paging: Paging,
    status: AlertStatus | None = None,
    severity: Severity | None = None,
) -> Page[AlertOut]:
    rows, total = incident_service.list_alerts(db, paging, status=status, severity=severity)
    return Page(items=rows, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/alerts/summary")
def alert_summary(_: Viewer, db: Db) -> AlertSummaryOut:
    """What still needs attention. Clients call this after reconnecting, so nothing is missed."""
    return incident_service.alert_summary(db)


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: uuid.UUID, actor: Handler, db: Db, runtime: AppRuntime) -> AlertOut:
    alert = incident_service.acknowledge_alert(db, actor, alert_id)
    runtime.security.incident_changed(alert.incident_id)
    return incident_service.alert_out(alert)


# Incidents


@router.get("/incidents")
def list_incidents(
    actor: Viewer,
    db: Db,
    paging: Paging,
    status: IncidentStatus | Literal["open"] | None = None,
    priority: Severity | None = None,
    camera_id: uuid.UUID | None = None,
    mine: bool = False,
    search: Annotated[str | None, Query(max_length=100)] = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> Page[IncidentOut]:
    rows, total = incident_service.list_incidents(
        db,
        paging,
        status=status,
        priority=priority,
        camera_id=camera_id,
        assignee_id=actor.user.id if mine else None,
        search=search,
        since=since,
        until=until,
    )
    return Page(items=rows, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/incidents/assignees")
def list_assignees(_: Handler, db: Db) -> list[PersonOut]:
    return [PersonOut.model_validate(u) for u in incident_service.assignees(db)]


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: uuid.UUID, actor: Viewer, db: Db) -> IncidentDetailOut:
    return _detail(db, actor, incident_id)


@router.patch("/incidents/{incident_id}/status")
def set_status(
    incident_id: uuid.UUID, data: StatusIn, actor: Handler, db: Db, runtime: AppRuntime
) -> IncidentDetailOut:
    incident_service.set_status(db, actor, incident_id, data.status, data.note)
    runtime.security.incident_changed(incident_id)
    return _detail(db, actor, incident_id)


@router.post("/incidents", status_code=201)
def create_incident(
    data: IncidentIn, actor: Handler, db: Db, runtime: AppRuntime
) -> IncidentDetailOut:
    incident = incident_service.create_incident(db, actor, data)
    runtime.security.incident_changed(incident.id)
    return _detail(db, actor, incident.id)


@router.put("/incidents/{incident_id}/priority")
def set_priority(
    incident_id: uuid.UUID, data: PriorityIn, actor: Handler, db: Db, runtime: AppRuntime
) -> IncidentDetailOut:
    incident_service.set_priority(db, actor, incident_id, data.priority)
    runtime.security.incident_changed(incident_id)
    return _detail(db, actor, incident_id)


@router.post("/incidents/{incident_id}/notes", status_code=201)
def add_note(
    incident_id: uuid.UUID, data: NoteIn, actor: Handler, db: Db, runtime: AppRuntime
) -> IncidentDetailOut:
    incident_service.add_note(db, actor, incident_id, data.text)
    runtime.security.incident_changed(incident_id)
    return _detail(db, actor, incident_id)


@router.put("/incidents/{incident_id}/assignee")
def assign(
    incident_id: uuid.UUID, data: AssigneeIn, actor: Handler, db: Db, runtime: AppRuntime
) -> IncidentDetailOut:
    incident_service.assign(db, actor, incident_id, data.assignee_id)
    runtime.security.incident_changed(incident_id)
    return _detail(db, actor, incident_id)


@router.post("/incidents/{incident_id}/confirm")
def confirm(
    incident_id: uuid.UUID, actor: Handler, db: Db, runtime: AppRuntime
) -> IncidentDetailOut:
    incident_service.confirm(db, actor, incident_id)
    runtime.security.incident_changed(incident_id)
    return _detail(db, actor, incident_id)


@router.put("/incidents/{incident_id}/keep-evidence")
def keep_evidence(
    incident_id: uuid.UUID,
    data: KeepEvidenceIn,
    actor: EvidenceManager,
    db: Db,
    runtime: AppRuntime,
) -> IncidentDetailOut:
    incident_service.set_keep_evidence(db, actor, incident_id, data.keep)
    runtime.security.incident_changed(incident_id)
    return _detail(db, actor, incident_id)


# Evidence


@router.get("/evidence")
def list_evidence(
    _: EvidenceViewer,
    db: Db,
    paging: Paging,
    kind: Literal["snapshot", "clip"] | None = None,
    camera_id: uuid.UUID | None = None,
    type: EventType | None = None,
) -> Page[EvidenceListOut]:
    rows, total = evidence_service.list_evidence(
        db, paging, kind=kind, camera_id=camera_id, event_type=type
    )
    items = [
        EvidenceListOut(
            **EvidenceOut.model_validate(evidence).model_dump(),
            event_type=event.type,
            event_summary=event.summary,
            severity=event.severity,
            camera_name=event.camera_name,
            incident_id=event.incident_id,
        )
        for evidence, event in rows
    ]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/evidence/{evidence_id}")
def get_evidence(evidence_id: uuid.UUID, _: EvidenceViewer, db: Db) -> EvidenceOut:
    return EvidenceOut.model_validate(evidence_service.get(db, evidence_id))


@router.get("/evidence/{evidence_id}/content", response_class=FileResponse)
def evidence_content(evidence_id: uuid.UUID, actor: EvidenceViewer, db: Db) -> FileResponse:
    """The picture or clip, for showing on a page."""
    evidence, path = evidence_service.open_file(db, actor, evidence_id, download=False)
    return FileResponse(path, media_type=evidence.media_type, headers=PRIVATE)


@router.get("/evidence/{evidence_id}/download", response_class=FileResponse)
def download_evidence(evidence_id: uuid.UUID, actor: EvidenceManager, db: Db) -> FileResponse:
    evidence, path = evidence_service.open_file(db, actor, evidence_id, download=True)
    name = f"{evidence.kind}-{evidence.starts_at:%Y%m%d-%H%M%S}Z-{evidence.id.hex[:8]}{path.suffix}"
    return FileResponse(path, media_type=evidence.media_type, filename=name, headers=PRIVATE)
