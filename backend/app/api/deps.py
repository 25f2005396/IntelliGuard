from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import RateLimited, Unauthorized
from app.core.logging import request_id_var
from app.core.permissions import Perm
from app.core.rate_limit import auth_limiter
from app.database.session import get_db
from app.schemas.common import PageParams, page_params
from app.services import auth_service
from app.services.context import Actor, RequestInfo
from app.services.runtime import Runtime

bearer = HTTPBearer(auto_error=False)

Db = Annotated[Session, Depends(get_db)]
Paging = Annotated[PageParams, Depends(page_params)]


def get_runtime(request: Request) -> Runtime:
    return request.app.state.runtime


AppRuntime = Annotated[Runtime, Depends(get_runtime)]


def request_info(request: Request) -> RequestInfo:
    return RequestInfo(
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        request_id=request_id_var.get(),
    )


Info = Annotated[RequestInfo, Depends(request_info)]


def current_actor(
    db: Db,
    info: Info,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Actor:
    if credentials is None:
        raise Unauthorized("Sign in to continue.")
    session = auth_service.authenticate(db, credentials.credentials)
    return Actor(user=session.user, session_id=session.id, request=info)


CurrentActor = Annotated[Actor, Depends(current_actor)]


def requires(*permissions: Perm) -> Callable[[Actor], Actor]:
    """All of them are needed."""

    def check(actor: CurrentActor) -> Actor:
        for permission in permissions:
            actor.require(permission)
        return actor

    return check


def limit_auth_attempts(info: Info) -> None:
    limit = get_settings().auth_requests_per_minute
    if not auth_limiter.allow(info.ip_address or "unknown", limit):
        raise RateLimited("Too many attempts. Wait a minute and try again.")
