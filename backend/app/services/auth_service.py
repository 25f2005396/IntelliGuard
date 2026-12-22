"""Sign-in, session rotation and password changes."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import get_settings
from app.core.errors import Invalid, NotFound, Unauthorized
from app.database.base import utcnow
from app.models import PasswordToken, User, UserSession
from app.services import audit_service
from app.services.context import Actor, RequestInfo

BAD_LOGIN = "Incorrect username or password, or the account is temporarily locked."
SESSION_ENDED = "Your session has ended. Sign in again."
RESET_LIFETIME = timedelta(hours=1)
RESETS_PER_HOUR = 3


@dataclass(frozen=True)
class IssuedTokens:
    access_token: str
    expires_in: int
    # None when another tab rotated moments ago and the browser already has the new cookie.
    refresh_token: str | None
    refresh_expires_at: datetime


def login(db: Session, identifier: str, password: str, request: RequestInfo) -> IssuedTokens:
    settings = get_settings()
    identifier = identifier.strip().lower()
    user = db.scalar(select(User).where((User.username == identifier) | (User.email == identifier)))
    # Always hash, even for unknown or locked accounts, to keep timing uniform.
    password_ok = security.verify_password(password, user.password_hash if user else None)
    now = utcnow()

    def fail(reason: str, message: str = BAD_LOGIN) -> Unauthorized:
        audit_service.record(
            db,
            "auth.login",
            request,
            actor=user,
            success=False,
            details={"reason": reason},
        )
        db.commit()
        return Unauthorized(message, code="invalid_credentials")

    if user is None:
        # The typed name is not logged: people sometimes enter their password there.
        raise fail("unknown_account")
    if user.locked_until and user.locked_until > now:
        raise fail("locked")
    if not password_ok:
        # Incremented in SQL so that parallel guesses are all counted.
        failures = db.scalar(
            update(User)
            .where(User.id == user.id)
            .values(failed_login_count=User.failed_login_count + 1)
            .returning(User.failed_login_count)
        )
        if failures and failures >= settings.max_failed_logins:
            user.failed_login_count = 0
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
        raise fail("bad_password")
    if not user.is_active:
        raise fail("deactivated", "This account has been deactivated. Contact an administrator.")

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    if user.password_hash and security.needs_rehash(user.password_hash):
        user.password_hash = security.hash_password(password)

    secret = security.new_secret()
    session = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=security.digest(secret),
        expires_at=now + timedelta(days=settings.refresh_token_days),
        ip_address=request.ip_address,
        user_agent=(request.user_agent or "")[:255] or None,
    )
    db.add(session)
    audit_service.record(db, "auth.login", request, actor=user)
    db.commit()
    return _issue(session, secret)


def refresh(db: Session, refresh_token: str | None, request: RequestInfo) -> IssuedTokens:
    session, secret = _parse_refresh(db, refresh_token)
    now = utcnow()
    if session is None or not is_usable(session, now):
        raise Unauthorized(SESSION_ENDED, code="session_ended")

    if security.digest_matches(secret, session.token_hash):
        new_secret = security.new_secret()
        # Compare-and-swap: of two simultaneous refreshes only one may rotate.
        rotated = db.execute(
            update(UserSession)
            .where(
                UserSession.id == session.id,
                UserSession.token_hash == session.token_hash,
                UserSession.revoked_at.is_(None),
            )
            .values(
                token_hash=security.digest(new_secret),
                previous_token_hash=session.token_hash,
                rotated_at=now,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        db.refresh(session)
        if rotated.rowcount == 1:
            return _issue(session, new_secret)
        if session.revoked_at is not None:
            raise Unauthorized(SESSION_ENDED, code="session_ended")

    grace = timedelta(seconds=get_settings().refresh_grace_seconds)
    if (
        security.digest_matches(secret, session.previous_token_hash)
        and session.rotated_at is not None
        and now - session.rotated_at <= grace
    ):
        return _issue(session, None)

    # A genuine session ID with a stale secret means the token was copied.
    session.revoked_at = now
    audit_service.record(
        db,
        "auth.refresh_reuse",
        request,
        actor=session.user,
        target=("session", session.id, session.user.username),
        success=False,
    )
    db.commit()
    raise Unauthorized(SESSION_ENDED, code="session_ended")


def logout(db: Session, refresh_token: str | None, request: RequestInfo) -> None:
    session, secret = _parse_refresh(db, refresh_token)
    if session is None or session.revoked_at is not None:
        return
    if not (
        security.digest_matches(secret, session.token_hash)
        or security.digest_matches(secret, session.previous_token_hash)
    ):
        return
    session.revoked_at = utcnow()
    audit_service.record(db, "auth.logout", request, actor=session.user)
    db.commit()


def authenticate(db: Session, access_token: str) -> UserSession:
    claims = security.decode_access_token(access_token)
    session = db.get(UserSession, claims.session_id) if claims else None
    if (
        claims is None
        or session is None
        or session.user_id != claims.user_id
        or not is_usable(session, utcnow())
    ):
        raise Unauthorized(SESSION_ENDED, code="session_ended")
    return session


def session_permissions(db: Session, session_id: uuid.UUID) -> frozenset[str]:
    """What the session may do now. Empty when it has ended."""
    session = db.get(UserSession, session_id)
    if session is None or not is_usable(session, utcnow()):
        return frozenset()
    return frozenset(session.user.role.permission_keys)


def is_usable(session: UserSession, now: datetime) -> bool:
    return session.revoked_at is None and session.expires_at > now and session.user.is_active


def change_password(db: Session, actor: Actor, current: str, new: str) -> None:
    user = actor.user
    if not security.verify_password(current, user.password_hash):
        audit_service.record(db, "auth.change_password", actor.request, actor=user, success=False)
        db.commit()
        raise Invalid("Your current password is incorrect.", code="wrong_password")
    if current == new:
        raise Invalid("Choose a password different from your current one.", code="weak_password")
    _set_password(user, new)
    revoke_sessions(db, user.id, keep=actor.session_id)
    audit_service.record(db, "auth.change_password", actor.request, actor=user)
    db.commit()


def request_reset(db: Session, identifier: str, request: RequestInfo) -> tuple[User, str] | None:
    """A link for someone who forgot the password. None if there is no such account."""
    identifier = identifier.strip().lower()
    user = db.scalar(select(User).where((User.username == identifier) | (User.email == identifier)))
    if user is None or not user.is_active:
        return None
    now = utcnow()
    recent = db.scalar(
        select(func.count(PasswordToken.id)).where(
            PasswordToken.user_id == user.id, PasswordToken.created_at > now - RESET_LIFETIME
        )
    )
    if (recent or 0) >= RESETS_PER_HOUR:
        return None  # Nobody can fill the mailbox of someone else.
    # Earlier links stay valid: anyone may ask, and must not cancel what an administrator issued.
    token = security.new_secret()
    db.add(
        PasswordToken(
            user_id=user.id, token_hash=security.digest(token), expires_at=now + RESET_LIFETIME
        )
    )
    audit_service.record(db, "auth.request_reset", request, target=("user", user.id, user.username))
    db.commit()
    return user, token


def create_password_link(db: Session, user: User) -> tuple[str, datetime]:
    """Issue a one-time link token, cancelling earlier ones. The caller commits."""
    now = utcnow()
    db.execute(
        update(PasswordToken)
        .where(PasswordToken.user_id == user.id, PasswordToken.used_at.is_(None))
        .values(used_at=now)
    )
    token = security.new_secret()
    expires_at = now + timedelta(hours=get_settings().password_link_hours)
    db.add(PasswordToken(user_id=user.id, token_hash=security.digest(token), expires_at=expires_at))
    return token, expires_at


def set_password_with_link(
    db: Session, token: str, new_password: str, request: RequestInfo
) -> None:
    now = utcnow()
    link = db.scalar(
        select(PasswordToken).where(PasswordToken.token_hash == security.digest(token))
    )
    if (
        link is None
        or link.used_at is not None
        or link.expires_at <= now
        or not link.user.is_active
    ):
        raise Invalid(
            "This link has expired or was already used. Get a new one.",
            code="invalid_link",
        )
    user = link.user
    _set_password(user, new_password)
    # Claim the link atomically, so it cannot be used twice at the same moment.
    claimed = db.execute(
        update(PasswordToken)
        .where(PasswordToken.id == link.id, PasswordToken.used_at.is_(None))
        .values(used_at=now)
    )
    if claimed.rowcount != 1:
        db.rollback()
        raise Invalid("This link was already used.", code="invalid_link")
    db.execute(
        update(PasswordToken)
        .where(PasswordToken.user_id == user.id, PasswordToken.used_at.is_(None))
        .values(used_at=now)
    )
    user.failed_login_count = 0
    user.locked_until = None
    revoke_sessions(db, user.id)
    audit_service.record(db, "auth.set_password", request, actor=user)
    db.commit()


def list_sessions(db: Session, user_id: uuid.UUID) -> list[UserSession]:
    return list(
        db.scalars(
            select(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > utcnow(),
            )
            .order_by(UserSession.updated_at.desc())
        )
    )


def revoke_own_session(db: Session, actor: Actor, session_id: uuid.UUID) -> None:
    session = db.get(UserSession, session_id)
    if session is None or session.user_id != actor.user.id or session.revoked_at is not None:
        raise NotFound("Session not found.")
    session.revoked_at = utcnow()
    audit_service.record_by(
        db, actor, "auth.revoke_session", ("session", session.id, actor.user.username)
    )
    db.commit()


def revoke_sessions(db: Session, user_id: uuid.UUID, keep: uuid.UUID | None = None) -> int:
    """The caller commits."""
    query = update(UserSession).where(
        UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
    )
    if keep is not None:
        query = query.where(UserSession.id != keep)
    return db.execute(query.values(revoked_at=utcnow())).rowcount


def check_password_strength(user: User, password: str) -> None:
    lowered = password.lower()
    if user.username in lowered or user.email.split("@")[0] in lowered:
        raise Invalid("The password must not contain your username or email.", code="weak_password")
    if len(set(password)) < 5:
        raise Invalid("Use a wider mix of characters.", code="weak_password")


def _set_password(user: User, password: str) -> None:
    check_password_strength(user, password)
    user.password_hash = security.hash_password(password)


def _parse_refresh(db: Session, token: str | None) -> tuple[UserSession | None, str]:
    session_id, _, secret = (token or "").partition(".")
    try:
        return db.get(UserSession, uuid.UUID(session_id)), secret
    except ValueError:
        return None, ""


def _issue(session: UserSession, secret: str | None) -> IssuedTokens:
    access_token, expires_in = security.create_access_token(session.user_id, session.id)
    return IssuedTokens(
        access_token=access_token,
        expires_in=expires_in,
        refresh_token=f"{session.id}.{secret}" if secret else None,
        refresh_expires_at=session.expires_at,
    )
