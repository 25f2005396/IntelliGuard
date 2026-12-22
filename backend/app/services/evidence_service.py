"""Evidence files: where they are, who looked at them and when they are removed."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import NotFound
from app.database.base import utcnow
from app.models import AuditLog, DetectionEvent, Evidence, Incident
from app.schemas.common import PageParams
from app.services import audit_service
from app.services.context import Actor

logger = logging.getLogger("intelliguard.evidence")
# Pages load the same picture again and again; that is still one viewing.
SAME_VIEWING = timedelta(minutes=10)


def folder_for(event_id: uuid.UUID, at: datetime) -> str:
    """The storage key without extension. Folders by day keep them small."""
    return f"evidence/{at:%Y/%m/%d}/{event_id}"


def path_of(evidence: Evidence) -> Path:
    return get_settings().storage_dir / evidence.storage_key


def record(db: Session, event: DetectionEvent, kind: str, facts: dict[str, Any]) -> Evidence:
    folder = folder_for(event.id, event.occurred_at).rpartition("/")[0]
    evidence = Evidence(
        event_id=event.id,
        kind=kind,
        storage_key=f"{folder}/{facts['name']}",
        **{k: facts[k] for k in ("media_type", "size_bytes", "sha256", "width", "height")},
        starts_at=datetime.fromtimestamp(facts["starts_at"], UTC),
        ends_at=datetime.fromtimestamp(facts["ends_at"], UTC),
    )
    db.add(evidence)
    return evidence


def list_evidence(
    db: Session,
    params: PageParams,
    *,
    kind: str | None = None,
    camera_id: uuid.UUID | None = None,
    event_type: str | None = None,
) -> tuple[list[tuple[Evidence, DetectionEvent]], int]:
    conditions = []
    if kind:
        conditions.append(Evidence.kind == kind)
    if camera_id:
        conditions.append(DetectionEvent.camera_id == camera_id)
    if event_type:
        conditions.append(DetectionEvent.type == event_type)
    joined = select(Evidence, DetectionEvent).join(
        DetectionEvent, DetectionEvent.id == Evidence.event_id
    )
    count = select(func.count(Evidence.id)).join(
        DetectionEvent, DetectionEvent.id == Evidence.event_id
    )
    total = db.scalar(count.where(*conditions)) or 0
    rows = db.execute(
        joined.where(*conditions)
        .order_by(Evidence.starts_at.desc(), Evidence.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return [(e, d) for e, d in rows], total


def open_file(
    db: Session, actor: Actor, evidence_id: uuid.UUID, *, download: bool
) -> tuple[Evidence, Path]:
    """The file to send. Every access is written to the audit log."""
    evidence = get(db, evidence_id)
    path = path_of(evidence)
    if not path.is_file():
        raise NotFound("The evidence file is missing on the server.", code="evidence_missing")
    action = "evidence.download" if download else "evidence.view"
    if download or not _viewed_recently(db, actor, evidence_id):
        event = evidence.event
        audit_service.record_by(
            db,
            actor,
            action,
            ("evidence", evidence.id, f"{evidence.kind}, {event.camera_name}"),
            event=str(event.id),
        )
        db.commit()
    return evidence, path


def get(db: Session, evidence_id: uuid.UUID) -> Evidence:
    evidence = db.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound("This evidence no longer exists.")
    return evidence


def _viewed_recently(db: Session, actor: Actor, evidence_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(AuditLog.id)
            .where(
                AuditLog.actor_id == actor.user.id,
                AuditLog.action == "evidence.view",
                AuditLog.target_id == str(evidence_id),
                AuditLog.created_at > utcnow() - SAME_VIEWING,
            )
            .limit(1)
        )
        is not None
    )


def purge(db: Session) -> None:
    """Remove evidence, events and incidents after their retention period.

    Incidents that someone marked to be kept are left alone.
    """
    settings, now = get_settings(), utcnow()
    evidence_limit = now - timedelta(days=settings.evidence_retention_days)
    event_limit = now - timedelta(days=settings.event_retention_days)
    kept = select(Incident.id).where(Incident.keep_evidence)
    not_kept = or_(DetectionEvent.incident_id.is_(None), DetectionEvent.incident_id.not_in(kept))
    old = db.scalars(
        select(Evidence)
        .join(DetectionEvent, DetectionEvent.id == Evidence.event_id)
        .where(
            not_kept,
            or_(Evidence.created_at < evidence_limit, DetectionEvent.occurred_at < event_limit),
        )
        .limit(5000)
    ).all()
    events = {e.event_id for e in old}
    paths = [path_of(e) for e in old]
    for evidence in old:
        db.delete(evidence)
    for event_id in events:
        db.execute(
            update(DetectionEvent)
            .where(DetectionEvent.id == event_id)
            .values(evidence_status="expired")
        )
    db.commit()
    # Files go last: a file without a row is cleaned up later, a row without a file misleads.
    for path in paths:
        _unlink(path)

    with_files = select(Evidence.event_id)
    db.execute(
        delete(DetectionEvent).where(
            not_kept,
            DetectionEvent.occurred_at < event_limit,
            DetectionEvent.id.not_in(with_files),
        )
    )
    in_use = select(DetectionEvent.incident_id).where(DetectionEvent.incident_id.is_not(None))
    db.execute(
        delete(Incident).where(
            Incident.last_event_at < event_limit,
            Incident.keep_evidence.is_(False),
            Incident.id.not_in(in_use),
        )
    )
    db.commit()


def clean_up(db: Session) -> None:
    """At start-up: remove files without a record and close what a crash left unfinished."""
    db.execute(
        update(DetectionEvent)
        .where(DetectionEvent.ended_at.is_(None), DetectionEvent.type != "boundary_crossing")
        .values(ended_at=DetectionEvent.occurred_at, end_reason="unknown")
    )
    fail_unfinished(db, utcnow())
    root = get_settings().storage_dir
    known = set(db.scalars(select(Evidence.storage_key)))
    for path in (root / "evidence").rglob("*"):
        if path.is_file() and path.relative_to(root).as_posix() not in known:
            _unlink(path)


def fail_unfinished(db: Session, before: datetime) -> list[DetectionEvent]:
    """Events whose evidence never arrived, for example because the vision process crashed."""
    events = list(
        db.scalars(
            select(DetectionEvent).where(
                DetectionEvent.evidence_status == "pending", DetectionEvent.created_at < before
            )
        )
    )
    for event in events:
        event.evidence_status = "partial" if event.evidence else "failed"
        event.evidence_error = "interrupted"
    db.commit()
    return events


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as error:  # Windows refuses while the file is being read.
        logger.warning("could not delete %s: %s", path.name, type(error).__name__)
