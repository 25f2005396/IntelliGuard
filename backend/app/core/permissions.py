"""Permission catalogue and default grants.

Only permissions that some endpoint enforces belong here. Later phases add theirs.
"""

from enum import StrEnum


class Perm(StrEnum):
    CAMERAS_VIEW = "cameras.view"
    CAMERAS_CONTROL = "cameras.control"
    CAMERAS_MANAGE = "cameras.manage"
    USERS_READ = "users.read"
    USERS_MANAGE = "users.manage"
    ROLES_MANAGE = "roles.manage"
    SETTINGS_READ = "settings.read"
    SETTINGS_MANAGE = "settings.manage"
    AUDIT_READ = "audit.read"
    SYSTEM_READ = "system.read"


DESCRIPTIONS: dict[Perm, str] = {
    Perm.CAMERAS_VIEW: "View cameras and live video",
    Perm.CAMERAS_CONTROL: "Start and stop cameras",
    Perm.CAMERAS_MANAGE: "Add, edit and remove cameras",
    Perm.USERS_READ: "View user accounts and roles",
    Perm.USERS_MANAGE: "Create, edit and deactivate user accounts",
    Perm.ROLES_MANAGE: "Change what each role can do",
    Perm.SETTINGS_READ: "View system settings",
    Perm.SETTINGS_MANAGE: "Change system settings",
    Perm.AUDIT_READ: "View the audit log",
    Perm.SYSTEM_READ: "View system health and performance",
}

SUPER_ADMIN = "super_admin"

# key -> (name, description, default permissions)
SYSTEM_ROLES: dict[str, tuple[str, str, frozenset[Perm]]] = {
    SUPER_ADMIN: (
        "Super Administrator",
        "Full access, including users, permissions and system configuration.",
        frozenset(Perm),
    ),
    "security_admin": (
        "Security Administrator",
        "Configures cameras, zones and rules, and manages incidents and evidence.",
        frozenset(
            {
                Perm.CAMERAS_VIEW,
                Perm.CAMERAS_CONTROL,
                Perm.CAMERAS_MANAGE,
                Perm.USERS_READ,
                Perm.SETTINGS_READ,
                Perm.AUDIT_READ,
                Perm.SYSTEM_READ,
            }
        ),
    ),
    "security_operator": (
        "Security Operator",
        "Monitors live feeds, acknowledges alerts and investigates incidents.",
        frozenset({Perm.CAMERAS_VIEW, Perm.CAMERAS_CONTROL, Perm.SYSTEM_READ}),
    ),
    "viewer": (
        "Viewer",
        "Read-only access to permitted information.",
        frozenset({Perm.CAMERAS_VIEW, Perm.SYSTEM_READ}),
    ),
}
