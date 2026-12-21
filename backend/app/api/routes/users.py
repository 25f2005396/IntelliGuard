import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import Db, Paging, requires
from app.core.permissions import Perm
from app.models import Role
from app.schemas.common import Page
from app.schemas.identity import (
    PasswordLinkOut,
    PermissionOut,
    RoleOut,
    RolePermissionsIn,
    UserCreatedOut,
    UserCreateIn,
    UserOut,
    UserUpdateIn,
)
from app.services import user_service
from app.services.context import Actor

router = APIRouter(tags=["users"])
Reader = Annotated[Actor, Depends(requires(Perm.USERS_READ))]
Manager = Annotated[Actor, Depends(requires(Perm.USERS_MANAGE))]
RoleManager = Annotated[Actor, Depends(requires(Perm.ROLES_MANAGE))]


def _role_out(role: Role, count: int) -> RoleOut:
    return RoleOut.model_validate(role).model_copy(update={"user_count": count})


@router.get("/users")
def list_users(
    _: Reader,
    db: Db,
    paging: Paging,
    search: Annotated[str | None, Query(max_length=100)] = None,
    role_id: uuid.UUID | None = None,
    is_active: bool | None = None,
) -> Page[UserOut]:
    users, total = user_service.list_users(
        db, paging, search=search, role_id=role_id, is_active=is_active
    )
    return Page(
        items=[UserOut.model_validate(u) for u in users],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/users", status_code=201)
def create_user(data: UserCreateIn, actor: Manager, db: Db) -> UserCreatedOut:
    user, token, expires_at = user_service.create_user(db, actor, data)
    return UserCreatedOut(
        user=UserOut.model_validate(user),
        password_link=PasswordLinkOut(token=token, expires_at=expires_at),
    )


@router.get("/users/{user_id}")
def get_user(user_id: uuid.UUID, _: Reader, db: Db) -> UserOut:
    return UserOut.model_validate(user_service.get_user(db, user_id))


@router.patch("/users/{user_id}")
def update_user(user_id: uuid.UUID, data: UserUpdateIn, actor: Manager, db: Db) -> UserOut:
    return UserOut.model_validate(user_service.update_user(db, actor, user_id, data))


@router.post("/users/{user_id}/password-link")
def password_link(user_id: uuid.UUID, actor: Manager, db: Db) -> PasswordLinkOut:
    token, expires_at = user_service.issue_password_link(db, actor, user_id)
    return PasswordLinkOut(token=token, expires_at=expires_at)


@router.post("/users/{user_id}/revoke-sessions", status_code=204)
def revoke_sessions(user_id: uuid.UUID, actor: Manager, db: Db) -> None:
    user_service.revoke_user_sessions(db, actor, user_id)


@router.get("/roles")
def list_roles(_: Reader, db: Db) -> list[RoleOut]:
    return [_role_out(role, count) for role, count in user_service.list_roles(db)]


@router.get("/permissions")
def list_permissions(_: Reader, db: Db) -> list[PermissionOut]:
    return [PermissionOut.model_validate(p) for p in user_service.list_permissions(db)]


@router.put("/roles/{role_id}/permissions")
def set_role_permissions(
    role_id: uuid.UUID, data: RolePermissionsIn, actor: RoleManager, db: Db
) -> RoleOut:
    role = user_service.set_role_permissions(db, actor, role_id, data.permissions)
    return _role_out(role, user_service.count_users_in_role(db, role.id))
