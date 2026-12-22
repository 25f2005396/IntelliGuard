import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.core.permissions import Perm
from app.schemas.common import ApiInput, ApiModel

Email = Annotated[EmailStr, AfterValidator(str.lower)]
Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,31}$"
    ),
]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
# The upper bound stops very long inputs from tying up the password hasher.
NewPassword = Annotated[str, Field(min_length=12, max_length=128)]
AnyPassword = Annotated[str, Field(min_length=1, max_length=128)]


class SecretInput(BaseModel):
    """Leaves whitespace alone, because it is meaningful in a password."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class LoginIn(SecretInput):
    identifier: str = Field(min_length=1, max_length=254, description="Username or email")
    password: AnyPassword


class ChangePasswordIn(SecretInput):
    current_password: AnyPassword
    new_password: NewPassword


class ForgotPasswordIn(SecretInput):
    identifier: str = Field(min_length=1, max_length=254)


class SignInOptions(BaseModel):
    password_reset: bool


class SetPasswordIn(SecretInput):
    token: str = Field(min_length=20, max_length=128)
    new_password: NewPassword


class AccessTokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int


class PermissionOut(ApiModel):
    key: str
    description: str


class RoleSummary(ApiModel):
    id: uuid.UUID
    key: str
    name: str


class RoleOut(RoleSummary):
    description: str
    is_system: bool
    permissions: list[PermissionOut]
    user_count: int = 0


class RolePermissionsIn(ApiInput):
    permissions: set[Perm]


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    username: str
    full_name: str
    role: RoleSummary
    is_active: bool
    is_pending: bool
    locked_until: datetime | None
    last_login_at: datetime | None
    created_at: datetime


class Workspace(BaseModel):
    organization_name: str
    timezone: str


class MeOut(BaseModel):
    user: UserOut
    permissions: list[str]
    workspace: Workspace
    email_alerts_from: str | None
    # Whether the server is set up to send email at all.
    email_available: bool


class UserCreateIn(ApiInput):
    email: Email
    username: Username
    full_name: FullName
    role_id: uuid.UUID


class UserUpdateIn(ApiInput):
    email: Email | None = None
    full_name: FullName | None = None
    role_id: uuid.UUID | None = None
    is_active: bool | None = None


class PasswordLinkOut(BaseModel):
    """The token is shown once; only its hash is stored."""

    token: str
    expires_at: datetime


class UserCreatedOut(BaseModel):
    user: UserOut
    password_link: PasswordLinkOut


class SessionOut(ApiModel):
    id: uuid.UUID
    ip_address: str | None
    user_agent: str | None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    is_current: bool = False
