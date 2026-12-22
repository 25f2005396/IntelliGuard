"""Permission catalogue and default grants.

Only permissions that some endpoint enforces belong here. Later phases add theirs.
"""

from enum import StrEnum


class Perm(StrEnum):
    CAMERAS_VIEW = "cameras.view"
    CAMERAS_CONTROL = "cameras.control"
    CAMERAS_MANAGE = "cameras.manage"
    ZONES_MANAGE = "zones.manage"
    INCIDENTS_VIEW = "incidents.view"
    INCIDENTS_MANAGE = "incidents.manage"
    EVIDENCE_VIEW = "evidence.view"
    EVIDENCE_MANAGE = "evidence.manage"
    IDENTITIES_VIEW = "identities.view"
    IDENTITIES_MANAGE = "identities.manage"
    ANALYTICS_VIEW = "analytics.view"
    RESEARCH_VIEW = "research.view"
    RESEARCH_MANAGE = "research.manage"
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
    Perm.ZONES_MANAGE: "Edit zones, boundaries, other rules, schedules and baselines",
    Perm.INCIDENTS_VIEW: "View events, alerts and incidents",
    Perm.INCIDENTS_MANAGE: "Open, prioritise, confirm and resolve incidents, and judge events",
    Perm.EVIDENCE_VIEW: "View evidence pictures and clips",
    Perm.EVIDENCE_MANAGE: "Download evidence and exempt it from automatic removal",
    Perm.IDENTITIES_VIEW: "View enrolled people and where they may have been seen",
    Perm.IDENTITIES_MANAGE: "Enrol people with their consent, and remove them",
    Perm.ANALYTICS_VIEW: "View statistics about events and movement",
    Perm.RESEARCH_VIEW: "View datasets, experiments and quality measurements",
    Perm.RESEARCH_MANAGE: "Register datasets and run experiments",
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
                Perm.ZONES_MANAGE,
                Perm.INCIDENTS_VIEW,
                Perm.INCIDENTS_MANAGE,
                Perm.EVIDENCE_VIEW,
                Perm.EVIDENCE_MANAGE,
                Perm.IDENTITIES_VIEW,
                Perm.IDENTITIES_MANAGE,
                Perm.ANALYTICS_VIEW,
                Perm.RESEARCH_VIEW,
                Perm.RESEARCH_MANAGE,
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
        frozenset(
            {
                Perm.CAMERAS_VIEW,
                Perm.CAMERAS_CONTROL,
                Perm.INCIDENTS_VIEW,
                Perm.INCIDENTS_MANAGE,
                Perm.EVIDENCE_VIEW,
                Perm.ANALYTICS_VIEW,
                Perm.SYSTEM_READ,
            }
        ),
    ),
    "viewer": (
        "Viewer",
        "Read-only access to permitted information.",
        frozenset({Perm.CAMERAS_VIEW, Perm.INCIDENTS_VIEW, Perm.ANALYTICS_VIEW, Perm.SYSTEM_READ}),
    ),
}
