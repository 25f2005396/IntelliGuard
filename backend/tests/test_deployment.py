"""What can be checked of the deployment without Docker: that its files fit the application."""

import io
import json
import re

import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import DataError

from app.core.config import BACKEND_DIR, REPO_DIR, Settings, get_settings
from app.database.base import Base
from app.database.session import new_session
from app.services import prometheus

COMPOSE = yaml.safe_load((REPO_DIR / "docker-compose.yml").read_text(encoding="utf-8"))


def test_the_schema_can_be_created_on_postgresql(monkeypatch):
    """Writes the SQL without a server. Whether PostgreSQL accepts it all is not tested here."""
    monkeypatch.setenv("IG_DATABASE_URL", "postgresql+psycopg://user:word@localhost/none")
    get_settings.cache_clear()
    output = io.StringIO()
    config = Config(BACKEND_DIR / "alembic.ini", output_buffer=output)
    command.upgrade(config, "head", sql=True)
    get_settings.cache_clear()
    created = set(re.findall(r"CREATE TABLE (\w+)", output.getvalue()))
    assert set(Base.metadata.tables) <= created
    assert "PRAGMA" not in output.getvalue()


def test_compose_uses_only_settings_that_exist():
    known = {f"IG_{name.upper()}" for name in Settings.model_fields}
    used = {k for k in COMPOSE["services"]["api"]["environment"] if k.startswith("IG_")}
    assert used <= known
    example = (REPO_DIR / "deploy" / ".env.example").read_text(encoding="utf-8")
    text = (REPO_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    offered = set(re.findall(r"^#? ?([A-Z_]+)=", example, re.M))
    assert set(re.findall(r"\$\{([A-Z_]+)", text)) == offered


def test_only_the_proxy_is_reachable_and_the_database_is_separate():
    services = COMPOSE["services"]
    published = {name for name, s in services.items() if "ports" in s}
    assert published == {"proxy", "grafana"}
    assert all(p.startswith("127.0.0.1:") for p in services["grafana"]["ports"])
    assert services["database"]["networks"] == ["data"]
    assert "data" not in services["proxy"]["networks"] + services["web"]["networks"]


def test_the_compose_settings_are_accepted(monkeypatch):
    for name, value in COMPOSE["services"]["api"]["environment"].items():
        filled = re.sub(r"\$\{[A-Z_]+:\?[^}]*\}|\$\{POSTGRES_PASSWORD\}", "x" * 40, value)
        monkeypatch.setenv(name, re.sub(r"\$\{[A-Z_]+:-([^}]*)\}", r"\1", filled))
    settings = Settings(_env_file=None)
    assert settings.environment == "production" and not settings.is_sqlite
    assert settings.public_url == "https://localhost"


def test_files_that_are_copied_exist():
    for name in ("backend", "frontend"):
        text = (REPO_DIR / name / "Dockerfile").read_text(encoding="utf-8")
        for line in re.findall(r"^COPY (?!--from)(.+)$", text, re.M):
            for source in line.split()[:-1]:
                assert (REPO_DIR / source).exists(), source
    for service in COMPOSE["services"].values():
        for volume in service.get("volumes", []):
            if volume.startswith("./"):
                assert (REPO_DIR / volume.partition(":")[0]).exists(), volume


def test_monitoring_asks_for_values_that_exist(app, client):
    with new_session() as db:
        text = prometheus.render(db, app.state.runtime)
    known = set(re.findall(r"^# TYPE (\w+)", text, re.M))
    # Only written once there is something to measure.
    source = (BACKEND_DIR / "app" / "services" / "prometheus.py").read_text(encoding="utf-8")
    known |= {f"intelliguard_{n}" for n in re.findall(r'"([a-z]+(?:_[a-z]+)+|cameras)"', source)}
    rules = (REPO_DIR / "deploy" / "alerts.yml").read_text(encoding="utf-8")
    board = json.loads((REPO_DIR / "deploy/grafana/dashboards/intelliguard.json").read_text())
    asked = " ".join(t["expr"] for p in board["panels"] for t in p["targets"]) + rules
    assert set(re.findall(r"\bintelliguard_\w+", asked)) <= known


def test_text_that_postgresql_refuses_is_a_bad_request(app, client):
    def broken() -> None:
        raise DataError("INSERT", {}, ValueError("cannot contain NUL"))

    app.add_api_route("/broken", broken)
    response = client.get("/broken")
    assert response.status_code == 422 and "NUL" not in response.text
