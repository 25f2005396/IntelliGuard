import uuid
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Response

from app.api.deps import AppRuntime, CurrentActor, Db, Info, limit_auth_attempts
from app.core.config import get_settings
from app.schemas.identity import (
    AccessTokenOut,
    ChangePasswordIn,
    ForgotPasswordIn,
    LoginIn,
    MeOut,
    SessionOut,
    SetPasswordIn,
    SignInOptions,
    UserOut,
    Workspace,
)
from app.schemas.security import EmailPreferenceIn
from app.services import auth_service, settings_service
from app.services.auth_service import IssuedTokens

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "ig_refresh"
COOKIE_PATH = "/api/v1/auth"

RefreshCookie = Annotated[str | None, Cookie(alias=COOKIE)]
Limited = Depends(limit_auth_attempts)


def _respond(response: Response, tokens: IssuedTokens) -> AccessTokenOut:
    if tokens.refresh_token:
        response.set_cookie(
            COOKIE,
            tokens.refresh_token,
            expires=tokens.refresh_expires_at,
            path=COOKIE_PATH,
            httponly=True,
            samesite="strict",
            secure=get_settings().cookie_secure,
        )
    return AccessTokenOut(access_token=tokens.access_token, expires_in=tokens.expires_in)


@router.post("/login", dependencies=[Limited])
def login(data: LoginIn, response: Response, db: Db, info: Info) -> AccessTokenOut:
    return _respond(response, auth_service.login(db, data.identifier, data.password, info))


@router.post("/refresh")
def refresh(response: Response, db: Db, info: Info, token: RefreshCookie = None) -> AccessTokenOut:
    return _respond(response, auth_service.refresh(db, token, info))


@router.post("/logout", status_code=204)
def logout(response: Response, db: Db, info: Info, token: RefreshCookie = None) -> None:
    auth_service.logout(db, token, info)
    response.delete_cookie(
        COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=get_settings().cookie_secure,
    )


@router.get("/me")
def me(actor: CurrentActor, db: Db) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(actor.user),
        permissions=sorted(actor.permissions),
        workspace=Workspace(**settings_service.get_all(db).model_dump()),
        email_alerts_from=actor.user.email_alerts_from,
        email_available=bool(get_settings().smtp_host),
    )


@router.put("/preferences", status_code=204)
def set_preferences(data: EmailPreferenceIn, actor: CurrentActor, db: Db) -> None:
    actor.user.email_alerts_from = data.email_alerts_from
    db.commit()


@router.post("/change-password", status_code=204, dependencies=[Limited])
def change_password(data: ChangePasswordIn, actor: CurrentActor, db: Db) -> None:
    auth_service.change_password(db, actor, data.current_password, data.new_password)


@router.get("/options")
def options() -> SignInOptions:
    """What the sign-in page may offer."""
    return SignInOptions(password_reset=bool(get_settings().smtp_host))


@router.post("/forgot-password", status_code=202, dependencies=[Limited])
def forgot_password(data: ForgotPasswordIn, info: Info, runtime: AppRuntime) -> None:
    """Always the same answer at the same speed, so it does not tell which accounts exist."""
    runtime.security.mailer.reset_password(data.identifier, info)


@router.post("/set-password", status_code=204, dependencies=[Limited])
def set_password(data: SetPasswordIn, db: Db, info: Info) -> None:
    auth_service.set_password_with_link(db, data.token, data.new_password, info)


@router.get("/sessions")
def sessions(actor: CurrentActor, db: Db) -> list[SessionOut]:
    return [
        SessionOut.model_validate(s).model_copy(update={"is_current": s.id == actor.session_id})
        for s in auth_service.list_sessions(db, actor.user.id)
    ]


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    auth_service.revoke_own_session(db, actor, session_id)
