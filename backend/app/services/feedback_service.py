"""What operators say about results. Kept for people and measurements, never for training."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.models import Camera, DetectionEvent, OperatorFeedback
from app.schemas.common import PageParams
from app.schemas.intelligence import FeedbackIn, MissedIn
from app.services import audit_service
from app.services.context import Actor


def judge(db: Session, actor: Actor, event_id: uuid.UUID, data: FeedbackIn) -> OperatorFeedback:
    event = db.get(DetectionEvent, event_id)
    if event is None:
        raise NotFound("This event no longer exists.")
    row = of_event(db, event_id) or OperatorFeedback(
        event_id=event_id,
        camera_id=event.camera_id,
        event_type=event.type,
        occurred_at=event.occurred_at,
    )
    before = row.verdict
    row.verdict, row.note = data.verdict, data.note
    row.user, row.author_label = actor.user, actor.user.full_name
    db.add(row)
    db.flush()
    target = ("detection_event", event.id, event.summary[:200])
    details = {"verdict": {"from": before, "to": data.verdict}}
    audit_service.record_by(db, actor, "feedback.judge", target, **details)
    db.commit()
    return row


def report_missed(db: Session, actor: Actor, data: MissedIn) -> OperatorFeedback:
    camera = db.get(Camera, data.camera_id)
    if camera is None:
        raise NotFound("This camera no longer exists.")
    row = OperatorFeedback(
        verdict="missed",
        **data.model_dump(),
        user=actor.user,
        author_label=actor.user.full_name,
    )
    db.add(row)
    db.flush()
    target = ("camera", camera.id, camera.name)
    audit_service.record_by(db, actor, "feedback.missed", target, type=data.event_type)
    db.commit()
    return row


def of_event(db: Session, event_id: uuid.UUID) -> OperatorFeedback | None:
    return db.scalar(select(OperatorFeedback).where(OperatorFeedback.event_id == event_id))


def list_feedback(
    db: Session,
    params: PageParams,
    *,
    verdict: str | None = None,
    event_type: str | None = None,
    camera_id: uuid.UUID | None = None,
    since: datetime | None = None,
) -> tuple[list[OperatorFeedback], int]:
    conditions = []
    if verdict:
        conditions.append(OperatorFeedback.verdict == verdict)
    if event_type:
        conditions.append(OperatorFeedback.event_type == event_type)
    if camera_id:
        conditions.append(OperatorFeedback.camera_id == camera_id)
    if since:
        conditions.append(OperatorFeedback.occurred_at >= since)
    total = db.scalar(select(func.count(OperatorFeedback.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(OperatorFeedback)
        .where(*conditions)
        .order_by(OperatorFeedback.created_at.desc(), OperatorFeedback.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total
