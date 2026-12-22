import json
import logging
from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from pydantic import ValidationError
from sqlalchemy import inspect

import app.models  # noqa: F401
from app.core.config import BACKEND_DIR, Settings
from app.core.logging import JsonFormatter
from app.core.rate_limit import RateLimiter
from app.database.base import Base, UTCDateTime
from app.database.session import get_engine
from app.main import ensure_schema_is_current
from tests.conftest import use_database

ALEMBIC = Config(BACKEND_DIR / "alembic.ini")


def test_health(client):
    assert client.get("/health/live").json() == client.get("/health/ready").json()


def test_status_reports_real_measurements(admin):
    import psutil

    status = admin("GET", "/system/status").json()
    assert status["memory_total_bytes"] == psutil.virtual_memory().total
    assert 0 < status["process_memory_bytes"] < status["memory_used_bytes"]
    assert status["database_engine"] == "sqlite" and status["database_latency_ms"] > 0
    assert (status["active_users"], status["active_sessions"]) == (1, 1)


def test_cpu_readings_are_shared_between_threads(monkeypatch):
    """Regression: psutil keeps a baseline per thread, so new worker threads reported 0%."""
    from collections import namedtuple
    from concurrent.futures import ThreadPoolExecutor

    from app.services import system_service

    Times = namedtuple("Times", "user idle")
    readings = iter([Times(100, 100), Times(140, 160)])
    monkeypatch.setattr(system_service.psutil, "cpu_times", lambda: next(readings))
    sampler = system_service.CpuSampler()
    sampler._taken_at -= 2
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(lambda _: sampler.read(), range(4))) == [40.0] * 4


def test_status_without_a_gpu(admin, monkeypatch):
    from app.services import system_service

    def missing():
        raise system_service.pynvml.NVMLError_LibraryNotFound

    monkeypatch.setattr(system_service.pynvml, "nvmlInit", missing)
    system_service._gpus.forget()
    assert admin("GET", "/system/status").json()["gpus"] == []
    system_service._gpus.forget()


def test_settings_persist_and_reach_the_workspace(admin):
    change = {"organization_name": "North Campus", "timezone": "Asia/Kolkata"}
    assert admin("PATCH", "/settings", json=change).json().items() >= change.items()
    assert admin("GET", "/auth/me").json()["workspace"] == change


def test_timezone_choices_include_current_names(admin):
    zones = admin("GET", "/settings/timezones").json()
    assert {"UTC", "Asia/Kolkata", "America/New_York"} <= set(zones)


@pytest.mark.parametrize("body", [{"timezone": "Mars/Base"}, {"organization_name": ""}, {"x": 1}])
def test_invalid_settings(admin, body):
    response = admin("PATCH", "/settings", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == next(iter(body))


def test_audit_log_records_actions_and_filters(admin, client):
    client.post("/api/v1/auth/login", json={"identifier": "my-secret-typo", "password": "x"})
    admin("PATCH", "/settings", json={"timezone": "Asia/Kolkata"})
    logs = admin("GET", "/audit-logs").json()
    newest = logs["items"][0]
    assert newest["action"] == "settings.update" and newest["actor_label"] == "root"
    assert newest["details"]["timezone"] == {"from": "UTC", "to": "Asia/Kolkata"}
    assert newest["request_id"]
    failures = admin("GET", "/audit-logs", params={"outcome": "failure"}).json()
    assert [i["details"]["reason"] for i in failures["items"]] == ["unknown_account"]
    assert "my-secret-typo" not in json.dumps(logs)
    by_action = admin("GET", "/audit-logs", params={"action": "settings"}).json()
    assert by_action["total"] == 1
    future = {"since": "2999-01-01T00:00:00Z"}
    assert admin("GET", "/audit-logs", params=future).json()["total"] == 0


def test_errors_are_structured_and_hide_internals(app):
    from fastapi.testclient import TestClient

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internals")

    with TestClient(app) as client:
        missing, crash = client.get("/nope"), client.get("/boom")
    for response, status in ((missing, 404), (crash, 500)):
        assert response.status_code == status
        assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
        assert response.headers["x-content-type-options"] == "nosniff"
    assert "secret internals" not in crash.text


def test_log_lines_are_json():
    record = logging.LogRecord("n", logging.INFO, "", 0, "hi %s", ("x",), None)
    record.fields = {"status": 200}
    entry = json.loads(JsonFormatter().format(record))
    assert (entry["message"], entry["status"]) == ("hi x", 200)


def test_rate_limiter_window():
    limiter = RateLimiter(window_seconds=10)
    assert [limiter.allow("a", 2, t) for t in (0, 1, 2)] == [True, True, False]
    assert limiter.allow("b", 2, 2)
    assert limiter.allow("a", 2, 10.5)


def test_naive_datetimes_are_refused():
    with pytest.raises(ValueError, match="Naive"):
        UTCDateTime().process_bind_param(datetime(2026, 1, 1), None)
    aware = UTCDateTime().process_result_value(datetime(2026, 1, 1), None)
    assert aware == datetime(2026, 1, 1, tzinfo=UTC)


def test_unsafe_configuration_is_refused(monkeypatch):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, secret_key="short")
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(_env_file=None, secret_key="x" * 40, environment="production")
    monkeypatch.delenv("IG_SECRET_KEY")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_migrations_match_models(app):
    with get_engine().connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, Base.metadata) == []


def test_migrations_downgrade_and_startup_checks_the_revision(tmp_path, monkeypatch):
    use_database(monkeypatch, tmp_path / "fresh.db")
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        ensure_schema_is_current()
    command.upgrade(ALEMBIC, "head")
    ensure_schema_is_current()
    command.downgrade(ALEMBIC, "base")
    assert inspect(get_engine()).get_table_names() == ["alembic_version"]


def test_migrations_render_for_postgresql(monkeypatch, capsys):
    """Checks SQL generation only; nothing is executed on PostgreSQL."""
    from tests.conftest import clear_caches

    monkeypatch.setenv("IG_DATABASE_URL", "postgresql+psycopg://u:p@localhost/x")
    clear_caches()
    command.upgrade(ALEMBIC, "head", sql=True)
    sql = capsys.readouterr().out
    assert "CREATE TABLE users" in sql and "TIMESTAMP WITH TIME ZONE" in sql
    clear_caches()


def test_create_admin_command(app, client, monkeypatch, capsys):
    import io
    import sys

    from app import cli

    argv = ["cli", "create-admin", "--username", "Ops", "--email", "ops@example.com"]
    monkeypatch.setattr(sys, "argv", [*argv, "--name", "Ops", "--password-stdin"])
    outcomes = []
    for typed in ("short\n", "correct horse battery\n", "correct horse battery\n"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(typed))
        outcomes.append(cli.main())
    assert outcomes == [1, 0, 1]
    captured = capsys.readouterr()
    assert "already in use" in captured.err and "short\n" not in captured.err
