import os
import shutil

os.environ.update(IG_ENVIRONMENT="test", IG_SECRET_KEY="test-only-secret-" + "x" * 32)

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.core.config import BACKEND_DIR, get_settings
from app.core.rate_limit import auth_limiter
from app.database import session as db_session
from app.main import create_app

PASSWORD = "correct horse battery"


def clear_caches():
    if db_session.get_engine.cache_info().currsize:
        db_session.get_engine().dispose()
    for cached in (get_settings, db_session.get_engine, db_session._factory):
        cached.cache_clear()


def use_database(monkeypatch, path):
    monkeypatch.setenv("IG_DATABASE_URL", f"sqlite:///{path.as_posix()}")
    monkeypatch.setenv("IG_STORAGE_DIR", str(path.parent / "storage"))
    clear_caches()


@pytest.fixture(scope="session")
def template_db(tmp_path_factory):
    """One migrated database per worker, copied for each test."""
    path = tmp_path_factory.mktemp("template") / "template.db"
    with pytest.MonkeyPatch.context() as patch:
        use_database(patch, path)
        command.upgrade(Config(BACKEND_DIR / "alembic.ini"), "head")
        clear_caches()
    return path


@pytest.fixture
def app(template_db, tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    shutil.copy(template_db, path)
    use_database(monkeypatch, path)
    auth_limiter.reset()
    yield create_app()
    clear_caches()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


class Api:
    """A signed-in user with their own cookie jar."""

    def __init__(self, app, identifier, password=PASSWORD):
        self.http = TestClient(app)
        response = self.http.post(
            "/api/v1/auth/login", json={"identifier": identifier, "password": password}
        )
        assert response.status_code == 200, response.text
        self.http.headers["Authorization"] = f"Bearer {response.json()['access_token']}"

    def __call__(self, method, path, **kwargs):
        return self.http.request(method, f"/api/v1{path}", **kwargs)


@pytest.fixture
def admin(app, client):
    from app.cli import create_admin

    create_admin("root", "root@example.com", "Root Admin", PASSWORD)
    return Api(app, "root")


@pytest.fixture
def make_user(app, client, admin):
    def make(role, username):
        response = admin(
            "POST",
            "/users",
            json={
                "email": f"{username}@example.com",
                "username": username,
                "full_name": username.title(),
                "role_id": role_id(admin, role),
            },
        )
        assert response.status_code == 201, response.text
        token = response.json()["password_link"]["token"]
        done = client.post(
            "/api/v1/auth/set-password", json={"token": token, "new_password": PASSWORD}
        )
        assert done.status_code == 204, done.text
        api = Api(app, username)
        api.id = response.json()["user"]["id"]
        return api

    return make


def role_id(api, key):
    return next(r["id"] for r in api("GET", "/roles").json() if r["key"] == key)


def error_code(response):
    return response.json()["error"]["code"]
