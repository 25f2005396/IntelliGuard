"""Who is acting and from where. Services receive this instead of an HTTP request."""

import uuid
from dataclasses import dataclass

from app.core.errors import Forbidden
from app.core.permissions import SUPER_ADMIN, Perm
from app.models import Role, User


@dataclass(frozen=True)
class RequestInfo:
    ip_address: str | None = None
    user_agent: str | None = None
    request_id: str | None = None


@dataclass(frozen=True)
class Actor:
    user: User
    session_id: uuid.UUID
    request: RequestInfo

    @property
    def permissions(self) -> set[str]:
        return self.user.role.permission_keys

    def require(self, permission: Perm) -> None:
        if permission not in self.permissions:
            raise Forbidden("Your role does not allow this action.", details={"need": permission})

    def require_authority_over(self, role: Role) -> None:
        """Stop anyone from granting, or acting on, more access than they have."""
        if self.user.role.key == SUPER_ADMIN:
            return
        if role.key == SUPER_ADMIN or not role.permission_keys <= self.permissions:
            raise Forbidden("That role has more access than yours.")
