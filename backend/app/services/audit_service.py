"""Writes and reads the audit log. The caller commits, so an entry shares its action's fate."""

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, User
from app.schemas.common import PageParams
from app.services.context import Actor, RequestInfo


def record(
    db: Session,
    action: str,
    request: RequestInfo,
    *,
    actor: User | None = None,
    actor_label: str | None = None,
    target: tuple[str, object, str] | None = None,
    success: bool = True,
    details: dict[str, Any] | None = None,
) -> None:
    """`target` is (type, id, label)."""
    kind, target_id, label = target or (None, None, None)
    db.add(
        AuditLog(
            action=action,
            outcome="success" if success else "failure",
            actor_id=actor.id if actor else None,
            actor_label=actor.username if actor else actor_label,
            target_type=kind,
            target_id=str(target_id) if target_id is not None else None,
            target_label=label,
            details=details or {},
            request_id=request.request_id,
            ip_address=request.ip_address,
        )
    )


def record_by(
    db: Session,
    actor: Actor,
    action: str,
    target: tuple[str, object, str] | None = None,
    **details: Any,
) -> None:
    record(db, action, actor.request, actor=actor.user, target=target, details=details)


def search(
    db: Session,
    params: PageParams,
    *,
    action: str | None = None,
    actor: str | None = None,
    outcome: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[list[AuditLog], int]:
    query = select(AuditLog)
    if action:
        query = query.where(AuditLog.action.startswith(action, autoescape=True))
    if actor:
        query = query.where(AuditLog.actor_label.icontains(actor, autoescape=True))
    if outcome:
        query = query.where(AuditLog.outcome == outcome)
    if since:
        query = query.where(AuditLog.created_at >= since)
    if until:
        query = query.where(AuditLog.created_at < until)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(AuditLog.created_at.desc(), AuditLog.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total
