import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import jwt
import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import PasswordToken, User, UserSession
from tests.conftest import PASSWORD, Api, error_code, role_id
from tests.mail import mail_server  # noqa: F401

LOGIN, REFRESH = "/api/v1/auth/login", "/api/v1/auth/refresh"


def login(client, password=PASSWORD, identifier="root"):
    return client.post(LOGIN, json={"identifier": identifier, "password": password})


def test_login_by_username_or_email_ignoring_case(admin, client):
    assert login(client).status_code == 200
    assert login(client, identifier="ROOT@Example.com").status_code == 200


def test_refresh_cookie_is_protected_and_not_in_the_body(admin, client):
    response = login(client)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1/auth" in cookie
    assert set(response.json()) == {"access_token", "token_type", "expires_in"}


def test_unknown_account_and_wrong_password_look_the_same(admin, client):
    wrong, unknown = login(client, "nope"), login(client, "nope", "nobody")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_account_locks_then_unlocks(admin, client):
    for _ in range(5):
        assert login(client, "wrong").status_code == 401
    assert login(client).status_code == 401
    with new_session() as db:
        db.execute(update(User).values(locked_until=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert login(client).status_code == 200


def test_attempts_are_rate_limited(admin, client, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_requests_per_minute", 3)
    codes = [login(client, "x", f"user{i}").status_code for i in range(4)]
    assert codes[-1] == 429


@pytest.mark.parametrize("claims", [{"typ": "other"}, {"exp": 1}])
def test_bad_access_tokens_are_rejected(admin, client, claims):
    secret = get_settings().secret_key.get_secret_value()
    good = admin.http.headers["Authorization"].removeprefix("Bearer ")
    payload = jwt.decode(good, secret, algorithms=["HS256"]) | claims
    for token in (
        jwt.encode(payload, secret, "HS256"),
        jwt.encode(payload | {"typ": "access", "exp": 9999999999}, "y" * 40, "HS256"),
        jwt.encode(payload | {"typ": "access", "exp": 9999999999}, None, "none"),
        "garbage",
    ):
        response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401


def test_refresh_rotates_and_reuse_revokes_the_session(admin):
    old = admin.http.cookies["ig_refresh"]
    assert admin.http.post(REFRESH).status_code == 200
    assert admin.http.cookies["ig_refresh"] != old
    with new_session() as db:
        db.execute(update(UserSession).values(rotated_at=utcnow() - timedelta(minutes=1)))
        db.commit()
    replay = {"headers": {"Cookie": f"ig_refresh={old}"}}
    admin.http.cookies.clear()
    assert admin.http.post(REFRESH, **replay).status_code == 401
    # The thief and the victim are both signed out.
    assert admin("GET", "/auth/me").status_code == 401


def test_previous_token_works_briefly_without_a_new_cookie(admin):
    old = admin.http.cookies["ig_refresh"]
    admin.http.post(REFRESH)
    admin.http.cookies.clear()
    response = admin.http.post(REFRESH, headers={"Cookie": f"ig_refresh={old}"})
    assert response.status_code == 200
    assert "set-cookie" not in response.headers


def test_simultaneous_refreshes_all_succeed_and_rotate_once(admin, app):
    from fastapi.testclient import TestClient

    cookie = {"Cookie": f"ig_refresh={admin.http.cookies['ig_refresh']}"}
    with ThreadPoolExecutor(8) as pool:
        responses = list(
            pool.map(lambda _: TestClient(app).post(REFRESH, headers=cookie), range(8))
        )
    assert [r.status_code for r in responses] == [200] * 8
    assert sum("set-cookie" in r.headers for r in responses) == 1


@pytest.mark.parametrize("cookie", [None, "junk", "a.b", "00000000-0000-0000-0000-000000000000.x"])
def test_malformed_refresh_tokens(client, cookie):
    headers = {"Cookie": f"ig_refresh={cookie}"} if cookie else {}
    assert client.post(REFRESH, headers=headers).status_code == 401


def test_logout_ends_the_session_at_once(admin):
    assert admin("POST", "/auth/logout").status_code == 204
    assert admin("GET", "/auth/me").status_code == 401


def test_change_password_keeps_only_this_session(admin, app, client):
    other = Api(app, "root")
    new = "a much better phrase"
    wrong = {"current_password": "wrong", "new_password": new}
    assert error_code(admin("POST", "/auth/change-password", json=wrong)) == "wrong_password"
    body = {"current_password": PASSWORD, "new_password": new}
    assert admin("POST", "/auth/change-password", json=body).status_code == 204
    assert admin("GET", "/auth/me").status_code == 200
    assert other("GET", "/auth/me").status_code == 401
    assert login(client).status_code == 401
    assert login(client, new).status_code == 200


@pytest.mark.parametrize("password", ["short", "my-root-password", "aaaaaaaaaaaaaaaa"])
def test_weak_passwords_are_rejected_without_echoing_them(admin, password):
    response = admin(
        "POST",
        "/auth/change-password",
        json={"current_password": PASSWORD, "new_password": password},
    )
    assert response.status_code == 422
    assert password not in response.text


def test_password_link_works_once_and_newer_links_replace_older(admin, client, make_user):
    user = make_user("viewer", "vera")
    first = admin("POST", f"/users/{user.id}/password-link").json()["token"]
    second = admin("POST", f"/users/{user.id}/password-link").json()["token"]

    def use(token):
        return client.post(
            "/api/v1/auth/set-password", json={"token": token, "new_password": "fresh new phrase"}
        )

    assert error_code(use(first)) == "invalid_link"
    assert use(second).status_code == 204
    assert error_code(use(second)) == "invalid_link"
    assert user("GET", "/auth/me").status_code == 401


def test_expired_password_link(admin, client, make_user):
    user = make_user("viewer", "vera")
    token = admin("POST", f"/users/{user.id}/password-link").json()["token"]
    with new_session() as db:
        db.execute(update(PasswordToken).values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
    body = {"token": token, "new_password": "fresh new phrase"}
    assert client.post("/api/v1/auth/set-password", json=body).status_code == 422


def test_secrets_are_stored_only_as_hashes(admin):
    created = admin(
        "POST",
        "/users",
        json={
            "email": "n@example.com",
            "username": "nina",
            "full_name": "Nina",
            "role_id": role_id(admin, "viewer"),
        },
    ).json()
    refresh_secret = admin.http.cookies["ig_refresh"].split(".")[1]
    with new_session() as db:
        assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
        assert (
            created["password_link"]["token"]
            not in db.scalars(select(PasswordToken.token_hash)).all()
        )
        assert refresh_secret not in db.scalars(select(UserSession.token_hash)).all()


def test_sessions_can_be_listed_and_revoked_by_their_owner_only(admin, app, make_user):
    other = Api(app, "root")
    viewer = make_user("viewer", "vera")
    sessions = admin("GET", "/auth/sessions").json()
    assert len(sessions) == 2 and sum(s["is_current"] for s in sessions) == 1
    target = next(s["id"] for s in sessions if not s["is_current"])
    assert viewer("DELETE", f"/auth/sessions/{target}").status_code == 404
    assert admin("DELETE", f"/auth/sessions/{target}").status_code == 204
    assert other("GET", "/auth/me").status_code == 401


# Password reset by email


def link_in(mail):
    return re.search(r"https://guard\.example/set-password#token=(\S+)", mail.get_content())[1]


def test_a_forgotten_password_is_reset_by_email(mail_server, app, client, make_user):
    make_user("viewer", "vera")

    def ask(identifier):
        response = client.post("/api/v1/auth/forgot-password", json={"identifier": identifier})
        app.state.runtime.security.mailer.flush()
        return response.status_code, response.content

    assert client.get("/api/v1/auth/options").json() == {"password_reset": True}
    # The answer does not tell whether the account exists.
    assert ask("nobody") == ask(" VERA@example.com ") == (202, b"null")
    (mail,) = mail_server.mails
    assert mail["To"] == "vera@example.com"
    new = "seven quiet lanterns"
    body = {"token": link_in(mail), "new_password": new}
    assert client.post("/api/v1/auth/set-password", json=body).status_code == 204
    signed_in = {"identifier": "vera", "password": new}
    assert client.post("/api/v1/auth/login", json=signed_in).status_code == 200
    assert client.post("/api/v1/auth/set-password", json=body).status_code == 422
    # Nobody can fill a mailbox. The link of the administrator was the first of three in this hour.
    for _ in range(4):
        ask("vera")
    assert len(mail_server.mails) == 2


def test_asking_for_a_reset_keeps_the_link_of_an_administrator(mail_server, app, client, admin):
    created = admin(
        "POST",
        "/users",
        json={
            "email": "nina@example.com",
            "username": "nina",
            "full_name": "Nina",
            "role_id": role_id(admin, "viewer"),
        },
    ).json()
    client.post("/api/v1/auth/forgot-password", json={"identifier": "nina"})
    app.state.runtime.security.mailer.flush()
    first, second = created["password_link"]["token"], link_in(mail_server.mails[0])
    path, new = "/api/v1/auth/set-password", "seven quiet lanterns"
    assert client.post(path, json={"token": first, "new_password": new}).status_code == 204
    # Once the password is set, no other link works.
    assert client.post(path, json={"token": second, "new_password": new}).status_code == 422


def test_without_a_mail_server_no_reset_is_offered(client):
    assert client.get("/api/v1/auth/options").json() == {"password_reset": False}
    response = client.post("/api/v1/auth/forgot-password", json={"identifier": "root"})
    assert response.status_code == 202
