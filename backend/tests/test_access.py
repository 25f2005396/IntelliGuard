import re

import pytest
from fastapi.routing import APIRoute

from tests.conftest import error_code, role_id

ANY = "00000000-0000-0000-0000-000000000000"
PUBLIC = {
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
    "/api/v1/auth/logout",
    "/api/v1/auth/set-password",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/options",
}
# (method, path, roles besides super_admin that may call it)
ADMINS = {"security_admin"}
EVERYONE = {"security_admin", "security_operator", "viewer"}
CONTROL = {"security_admin", "security_operator"}
MATRIX = [
    ("GET", "/cameras", EVERYONE),
    ("POST", "/cameras", {"security_admin"}),
    ("POST", "/cameras/test", {"security_admin"}),
    ("POST", "/videos/uploads", {"security_admin"}),
    ("PUT", f"/videos/uploads/{ANY}?offset=0", {"security_admin"}),
    ("POST", "/videos", {"security_admin"}),
    ("GET", f"/cameras/{ANY}", EVERYONE),
    ("PUT", f"/cameras/{ANY}", {"security_admin"}),
    ("DELETE", f"/cameras/{ANY}", {"security_admin"}),
    ("POST", f"/cameras/{ANY}/connect", CONTROL),
    ("POST", f"/cameras/{ANY}/disconnect", CONTROL),
    ("GET", f"/cameras/{ANY}/history", EVERYONE),
    ("GET", f"/cameras/{ANY}/tracks", EVERYONE),
    ("GET", "/camera-groups", EVERYONE),
    ("POST", "/camera-groups", {"security_admin"}),
    ("PUT", f"/camera-groups/{ANY}", {"security_admin"}),
    ("DELETE", f"/camera-groups/{ANY}", {"security_admin"}),
    ("GET", "/surveillance/status", EVERYONE),
    ("POST", "/surveillance/start", CONTROL),
    ("POST", "/surveillance/stop", CONTROL),
    ("GET", "/surveillance/stream", EVERYONE),
    ("GET", "/zones", EVERYONE),
    ("POST", "/zones", {"security_admin"}),
    ("PUT", f"/zones/{ANY}", {"security_admin"}),
    ("DELETE", f"/zones/{ANY}", {"security_admin"}),
    ("GET", "/boundaries", EVERYONE),
    ("POST", "/boundaries", {"security_admin"}),
    ("PUT", f"/boundaries/{ANY}", {"security_admin"}),
    ("DELETE", f"/boundaries/{ANY}", {"security_admin"}),
    ("GET", "/schedules", EVERYONE),
    ("POST", "/schedules", {"security_admin"}),
    ("PUT", f"/schedules/{ANY}", {"security_admin"}),
    ("DELETE", f"/schedules/{ANY}", {"security_admin"}),
    ("GET", "/activity-rules", EVERYONE),
    ("POST", "/activity-rules", {"security_admin"}),
    ("PUT", f"/activity-rules/{ANY}", {"security_admin"}),
    ("DELETE", f"/activity-rules/{ANY}", {"security_admin"}),
    ("GET", "/camera-links", EVERYONE),
    ("POST", "/camera-links", {"security_admin"}),
    ("PUT", f"/camera-links/{ANY}", {"security_admin"}),
    ("DELETE", f"/camera-links/{ANY}", {"security_admin"}),
    ("GET", "/associations", CONTROL),
    ("GET", f"/associations/{ANY}/sequence", CONTROL),
    ("GET", f"/associations/{ANY}/pictures/from", CONTROL),
    ("PUT", f"/associations/{ANY}/review", CONTROL),
    ("GET", "/identities", {"security_admin"}),
    ("POST", "/identities", {"security_admin"}),
    ("PUT", f"/identities/{ANY}", {"security_admin"}),
    ("DELETE", f"/identities/{ANY}", {"security_admin"}),
    ("POST", f"/identities/{ANY}/portraits", {"security_admin"}),
    ("DELETE", f"/identities/{ANY}/portraits", {"security_admin"}),
    ("GET", "/identity-sightings", {"security_admin"}),
    ("PUT", f"/identity-sightings/{ANY}/review", {"security_admin"}),
    ("GET", "/events", EVERYONE),
    ("GET", f"/events/{ANY}", EVERYONE),
    ("GET", "/alerts", EVERYONE),
    ("GET", "/alerts/summary", EVERYONE),
    ("POST", f"/alerts/{ANY}/acknowledge", CONTROL),
    ("GET", "/incidents", EVERYONE),
    ("GET", "/incidents/assignees", CONTROL),
    ("GET", f"/incidents/{ANY}", EVERYONE),
    ("PATCH", f"/incidents/{ANY}/status", CONTROL),
    ("POST", f"/incidents/{ANY}/notes", CONTROL),
    ("PUT", f"/incidents/{ANY}/assignee", CONTROL),
    ("POST", f"/incidents/{ANY}/confirm", CONTROL),
    ("PUT", f"/incidents/{ANY}/keep-evidence", {"security_admin"}),
    ("POST", "/incidents", CONTROL),
    ("PUT", f"/incidents/{ANY}/priority", CONTROL),
    ("PUT", f"/events/{ANY}/feedback", CONTROL),
    ("GET", "/feedback", EVERYONE),
    ("POST", "/feedback/missed", CONTROL),
    ("GET", "/intelligence/correlations", EVERYONE),
    ("POST", "/intelligence/search", EVERYONE),
    ("GET", f"/intelligence/incidents/{ANY}/analysis", EVERYONE),
    ("GET", "/analytics/overview", EVERYONE),
    ("GET", "/analytics/events", EVERYONE),
    ("GET", "/analytics/cameras", EVERYONE),
    ("GET", "/reports/summary", EVERYONE),
    ("GET", "/reports/export", EVERYONE),
    ("GET", "/system/history", EVERYONE),
    ("GET", "/system/errors", EVERYONE),
    ("DELETE", "/system/errors", set()),
    ("GET", "/datasets", ADMINS),
    ("GET", "/datasets/folders", ADMINS),
    ("POST", "/datasets", ADMINS),
    ("PATCH", f"/datasets/{ANY}", ADMINS),
    ("DELETE", f"/datasets/{ANY}", ADMINS),
    ("GET", "/experiments", ADMINS),
    ("POST", "/experiments", ADMINS),
    ("GET", "/experiments/export", ADMINS),
    ("GET", f"/experiments/{ANY}", ADMINS),
    ("POST", f"/experiments/{ANY}/repeat", ADMINS),
    ("POST", f"/experiments/{ANY}/cancel", ADMINS),
    ("DELETE", f"/experiments/{ANY}", ADMINS),
    ("GET", "/research/models", ADMINS),
    ("GET", "/research/feedback", ADMINS),
    ("GET", "/research/feedback/export", ADMINS),
    ("GET", "/floor-plans", EVERYONE),
    ("POST", "/floor-plans", ADMINS),
    ("PUT", f"/floor-plans/{ANY}", ADMINS),
    ("DELETE", f"/floor-plans/{ANY}", ADMINS),
    ("PUT", f"/floor-plans/{ANY}/layout", ADMINS),
    ("PUT", f"/floor-plans/{ANY}/picture", ADMINS),
    ("GET", f"/floor-plans/{ANY}/picture", EVERYONE),
    ("GET", f"/floor-plans/{ANY}/state", EVERYONE),
    ("GET", "/analytics/heatmaps", EVERYONE),
    ("GET", "/correlation-rules", EVERYONE),
    ("POST", "/correlation-rules", {"security_admin"}),
    ("PUT", f"/correlation-rules/{ANY}", {"security_admin"}),
    ("DELETE", f"/correlation-rules/{ANY}", {"security_admin"}),
    ("GET", "/analytics/anomalies", EVERYONE),
    ("PUT", f"/analytics/anomalies/{ANY}", {"security_admin"}),
    ("POST", f"/analytics/anomalies/{ANY}/calibrate", {"security_admin"}),
    ("GET", "/evidence", CONTROL),
    ("GET", f"/evidence/{ANY}", CONTROL),
    ("GET", f"/evidence/{ANY}/content", CONTROL),
    ("GET", f"/evidence/{ANY}/download", {"security_admin"}),
    ("GET", "/users", {"security_admin"}),
    ("GET", f"/users/{ANY}", {"security_admin"}),
    ("POST", "/users", set()),
    ("PATCH", f"/users/{ANY}", set()),
    ("POST", f"/users/{ANY}/password-link", set()),
    ("POST", f"/users/{ANY}/revoke-sessions", set()),
    ("GET", "/roles", {"security_admin"}),
    ("GET", "/permissions", {"security_admin"}),
    ("PUT", f"/roles/{ANY}/permissions", set()),
    ("GET", "/settings", {"security_admin"}),
    ("GET", "/settings/timezones", {"security_admin"}),
    ("PATCH", "/settings", set()),
    ("GET", "/models", {"security_admin"}),
    ("GET", "/audit-logs", {"security_admin"}),
    ("GET", "/system/status", {"security_admin", "security_operator", "viewer"}),
]


def api_operations(client):
    for path, methods in client.app.openapi()["paths"].items():
        if path.startswith("/api/v1"):
            yield from ((m.upper(), path) for m in methods)


def test_every_endpoint_requires_sign_in(client):
    operations = list(api_operations(client))
    assert len(operations) > 15
    for method, path in operations:
        if path in PUBLIC:
            continue
        url = path
        for name in ("user_id", "role_id", "session_id", "camera_id", "group_id", "upload_id"):
            url = url.replace(f"{{{name}}}", ANY)
        assert client.request(method, url).status_code == 401, (method, path)


def test_matrix_covers_every_permissioned_endpoint(client):
    listed = {
        (m, re.sub("pictures/from$", "pictures/*", p.partition("?")[0].replace(ANY, "*")))
        for m, p, _ in MATRIX
    }
    actual = set()
    for method, path in api_operations(client):
        short = path.removeprefix("/api/v1")
        if not short.startswith("/auth"):
            actual.add(
                (method, "/".join("*" if s.startswith("{") else s for s in short.split("/")))
            )
    assert listed == actual


@pytest.mark.parametrize("role", ["security_admin", "security_operator", "viewer"])
def test_roles_reach_only_what_they_should(make_user, role):
    user = make_user(role, "casey")
    for method, path, allowed in MATRIX:
        status = user(method, path, json={} if method in ("POST", "PATCH", "PUT") else None)
        assert (status.status_code != 403) == (role in allowed), (role, method, path)


def test_user_lifecycle(admin, make_user):
    user = make_user("viewer", "vera")
    found = admin("GET", "/users", params={"search": "VERA"}).json()
    assert found["total"] == 1 and found["items"][0]["is_pending"] is False
    assert admin("GET", "/users", params={"search": "%"}).json()["total"] == 0

    updated = admin(
        "PATCH",
        f"/users/{user.id}",
        json={"full_name": "Vera B", "role_id": role_id(admin, "security_operator")},
    ).json()
    assert (updated["full_name"], updated["role"]["key"]) == ("Vera B", "security_operator")

    assert admin("PATCH", f"/users/{user.id}", json={"is_active": False}).status_code == 200
    assert user("GET", "/auth/me").status_code == 401
    assert admin("POST", f"/users/{user.id}/password-link").status_code == 409


def test_duplicate_users_conflict(admin, make_user):
    make_user("viewer", "vera")
    body = {"username": "VERA", "email": "x@example.com", "full_name": "V"}
    response = admin("POST", "/users", json=body | {"role_id": role_id(admin, "viewer")})
    assert response.status_code == 409
    assert response.json()["error"]["details"] == {"field": "username"}


def test_pagination(admin, make_user):
    for name in ("abe", "bea", "cal"):
        make_user("viewer", name)
    pages = [admin("GET", "/users", params={"page_size": 2, "page": n}).json() for n in (1, 2)]
    names = [u["username"] for p in pages for u in p["items"]]
    assert pages[0]["total"] == 4 and sorted(names) == ["abe", "bea", "cal", "root"]
    assert admin("GET", "/users", params={"page_size": 101}).status_code == 422


def test_admin_cannot_lock_themselves_out(admin):
    me = admin("GET", "/auth/me").json()["user"]["id"]
    for change in ({"is_active": False}, {"role_id": role_id(admin, "viewer")}):
        assert admin("PATCH", f"/users/{me}", json=change).status_code == 409


def test_last_super_admin_is_protected(app, admin, make_user):
    from app.database.session import new_session
    from app.models import User

    second = make_user("super_admin", "sam")
    me = admin("GET", "/auth/me").json()["user"]["id"]
    assert second("PATCH", f"/users/{me}", json={"is_active": False}).status_code == 200
    # An invited account that never set a password does not count as a working administrator.
    import uuid

    with new_session() as db:
        root = db.get(User, uuid.UUID(me))
        root.is_active, root.password_hash = True, None
        db.commit()
    from app.core.errors import Conflict
    from app.services.user_service import _ensure_another_super_admin

    with new_session() as db, pytest.raises(Conflict):
        _ensure_another_super_admin(db, db.get(User, uuid.UUID(second.id)))


def test_no_escalation_through_delegated_permissions(admin, make_user):
    delegate = make_user("security_admin", "dana")
    make_user("viewer", "vera")
    grants = ["cameras.view", "incidents.view", "users.read", "users.manage"]
    grants += ["analytics.view", "roles.manage", "system.read"]
    path = f"/roles/{role_id(admin, 'security_admin')}/permissions"
    assert admin("PUT", path, json={"permissions": grants}).status_code == 200

    body = {"username": "evil", "email": "e@example.com", "full_name": "E"}
    root_role = role_id(admin, "super_admin")
    assert delegate("POST", "/users", json=body | {"role_id": root_role}).status_code == 403
    root = admin("GET", "/auth/me").json()["user"]["id"]
    assert delegate("PATCH", f"/users/{root}", json={"full_name": "Hi"}).status_code == 403
    assert delegate("POST", f"/users/{root}/password-link").status_code == 403
    assert delegate("POST", f"/users/{root}/revoke-sessions").status_code == 403
    # Cannot grant a permission it lacks, even to a lower role.
    viewer_path = f"/roles/{role_id(admin, 'viewer')}/permissions"
    assert delegate("PUT", viewer_path, json={"permissions": ["audit.read"]}).status_code == 403
    assert delegate("PUT", viewer_path, json={"permissions": ["users.read"]}).status_code == 200


def test_super_admin_role_is_fixed(admin):
    path = f"/roles/{role_id(admin, 'super_admin')}/permissions"
    assert admin("PUT", path, json={"permissions": []}).status_code == 409


def test_permission_changes_apply_at_once_and_survive_restart(admin, make_user):
    from app.database.session import new_session
    from app.services.user_service import sync_permissions

    viewer = make_user("viewer", "vera")
    path = f"/roles/{role_id(admin, 'viewer')}/permissions"
    admin("PUT", path, json={"permissions": ["audit.read"]})
    with new_session() as db:
        sync_permissions(db)
    assert viewer("GET", "/audit-logs").status_code == 200
    assert error_code(viewer("GET", "/system/status")) == "forbidden"


def test_routes_are_synchronous(client):
    """Database calls block, so an async endpoint would stall the event loop."""
    import inspect

    from app.api.routes import auth, cameras, incidents, rules, system, users

    for module in (auth, users, cameras, incidents, rules, system):
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            if (
                route.path != "/videos/uploads/{upload_id}"
            ):  # Awaits the upload and does its file work in threads.
                assert not inspect.iscoroutinefunction(route.endpoint), route.path
