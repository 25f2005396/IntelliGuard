"""User and role administration."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Forbidden, NotFound
from app.core.permissions import DESCRIPTIONS, SUPER_ADMIN, SYSTEM_ROLES, Perm
from app.models import Permission, Role, User
from app.schemas.common import PageParams
from app.schemas.identity import UserCreateIn, UserUpdateIn
from app.services import audit_service, auth_service
from app.services.context import Actor


def sync_permissions(db: Session) -> None:
    """Create missing permissions and system roles.

    A permission is granted to its default roles only when it is first added, so changes that an
    administrator makes afterwards survive restarts.
    """
    existing = {p.key: p for p in db.scalars(select(Permission))}
    added = {
        perm: Permission(key=perm.value, description=text)
        for perm, text in DESCRIPTIONS.items()
        if perm.value not in existing
    }
    db.add_all(added.values())
    for key, stale in existing.items():
        if key not in set(Perm):
            db.delete(stale)
        else:
            stale.description = DESCRIPTIONS[Perm(key)]

    roles = {r.key: r for r in db.scalars(select(Role))}
    for key, (name, description, defaults) in SYSTEM_ROLES.items():
        role = roles.get(key)
        if role is None:
            role = Role(key=key, name=name, description=description, is_system=True)
            db.add(role)
            grants = set(defaults)
        else:
            grants = defaults & added.keys()
        for perm in grants:
            role.permissions.append(added.get(perm) or existing[perm.value])
    db.commit()


def list_users(
    db: Session,
    params: PageParams,
    *,
    search: str | None = None,
    role_id: uuid.UUID | None = None,
    is_active: bool | None = None,
) -> tuple[list[User], int]:
    conditions = []
    if search:
        conditions.append(
            User.username.icontains(search, autoescape=True)
            | User.email.icontains(search, autoescape=True)
            | User.full_name.icontains(search, autoescape=True)
        )
    if role_id:
        conditions.append(User.role_id == role_id)
    if is_active is not None:
        conditions.append(User.is_active == is_active)
    total = db.scalar(select(func.count(User.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(User)
        .where(*conditions)
        .order_by(User.full_name, User.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total


def get_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found.")
    return user


def create_user(db: Session, actor: Actor, data: UserCreateIn) -> tuple[User, str, datetime]:
    role = _get_role(db, data.role_id)
    actor.require_authority_over(role)
    _ensure_unique(db, email=data.email, username=data.username)
    user = User(
        email=data.email,
        username=data.username,
        full_name=data.full_name,
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    token, expires_at = auth_service.create_password_link(db, user)
    audit_service.record_by(db, actor, "users.create", _target(user), role=role.key)
    db.commit()
    return user, token, expires_at


def update_user(db: Session, actor: Actor, user_id: uuid.UUID, data: UserUpdateIn) -> User:
    user = get_user(db, user_id)
    actor.require_authority_over(user.role)
    changes: dict[str, object] = {}

    if data.email is not None and data.email != user.email:
        _ensure_unique(db, email=data.email)
        changes["email"] = {"from": user.email, "to": data.email}
        user.email = data.email
    if data.full_name is not None and data.full_name != user.full_name:
        changes["full_name"] = {"from": user.full_name, "to": data.full_name}
        user.full_name = data.full_name

    new_role = _get_role(db, data.role_id) if data.role_id else user.role
    role_changes = new_role.id != user.role_id
    deactivates = data.is_active is False and user.is_active
    if (role_changes or deactivates) and user.id == actor.user.id:
        raise Conflict("You cannot change your own role or deactivate yourself.")
    if user.role.key == SUPER_ADMIN and (role_changes or deactivates):
        _ensure_another_super_admin(db, user)
    if role_changes:
        actor.require_authority_over(new_role)
        changes["role"] = {"from": user.role.key, "to": new_role.key}
        user.role = new_role
    if data.is_active is not None and data.is_active != user.is_active:
        changes["is_active"] = {"from": user.is_active, "to": data.is_active}
        user.is_active = data.is_active
        if deactivates:
            auth_service.revoke_sessions(db, user.id)

    if changes:
        audit_service.record_by(db, actor, "users.update", _target(user), **changes)
    db.commit()
    return user


def issue_password_link(db: Session, actor: Actor, user_id: uuid.UUID) -> tuple[str, datetime]:
    user = get_user(db, user_id)
    actor.require_authority_over(user.role)
    if not user.is_active:
        raise Conflict("Reactivate this account before issuing a password link.")
    token, expires_at = auth_service.create_password_link(db, user)
    audit_service.record_by(db, actor, "users.password_link", _target(user))
    db.commit()
    return token, expires_at


def revoke_user_sessions(db: Session, actor: Actor, user_id: uuid.UUID) -> None:
    user = get_user(db, user_id)
    actor.require_authority_over(user.role)
    count = auth_service.revoke_sessions(db, user.id)
    audit_service.record_by(db, actor, "users.revoke_sessions", _target(user), count=count)
    db.commit()


def list_roles(db: Session) -> list[tuple[Role, int]]:
    counts = dict(db.execute(select(User.role_id, func.count()).group_by(User.role_id)).all())
    order = list(SYSTEM_ROLES)
    roles = sorted(
        db.scalars(select(Role)),
        key=lambda r: (order.index(r.key) if r.key in order else len(order), r.name),
    )
    return [(role, counts.get(role.id, 0)) for role in roles]


def list_permissions(db: Session) -> list[Permission]:
    return list(db.scalars(select(Permission).order_by(Permission.key)))


def set_role_permissions(
    db: Session, actor: Actor, role_id: uuid.UUID, permissions: set[Perm]
) -> Role:
    role = _get_role(db, role_id)
    if role.key == SUPER_ADMIN:
        raise Conflict("The Super Administrator role always has full access.")
    actor.require_authority_over(role)
    wanted = {p.value for p in permissions}
    added, removed = wanted - role.permission_keys, role.permission_keys - wanted
    if not added <= actor.permissions:
        raise Forbidden("You cannot grant permissions that you do not have.")
    if added or removed:
        role.permissions = list(db.scalars(select(Permission).where(Permission.key.in_(wanted))))
        audit_service.record_by(
            db,
            actor,
            "roles.update_permissions",
            ("role", role.id, role.name),
            added=sorted(added),
            removed=sorted(removed),
        )
        db.commit()
    return role


def count_users_in_role(db: Session, role_id: uuid.UUID) -> int:
    return db.scalar(select(func.count(User.id)).where(User.role_id == role_id)) or 0


def _get_role(db: Session, role_id: uuid.UUID) -> Role:
    role = db.get(Role, role_id)
    if role is None:
        raise NotFound("Role not found.")
    return role


def _ensure_unique(db: Session, *, email: str, username: str | None = None) -> None:
    if db.scalar(select(User.id).where(User.email == email)):
        raise Conflict("That email address is already in use.", details={"field": "email"})
    if username and db.scalar(select(User.id).where(User.username == username)):
        raise Conflict("That username is already in use.", details={"field": "username"})


def _ensure_another_super_admin(db: Session, user: User) -> None:
    others = db.scalar(
        select(func.count(User.id))
        .join(User.role)
        .where(
            Role.key == SUPER_ADMIN,
            User.id != user.id,
            User.is_active,
            User.password_hash.is_not(None),
        )
    )
    if not others:
        raise Conflict("At least one active Super Administrator is required.")


def _target(user: User) -> tuple[str, object, str]:
    return ("user", user.id, user.username)
