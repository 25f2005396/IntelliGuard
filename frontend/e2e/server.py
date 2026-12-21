"""Starts the real API on port 8100 with a fresh database for the browser tests."""

import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

backend = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(backend))
folder = Path(tempfile.mkdtemp(prefix="intelliguard-e2e-"))
os.environ.update(
    IG_ENVIRONMENT="test",
    IG_SECRET_KEY=secrets.token_urlsafe(48),
    IG_DATABASE_URL=f"sqlite:///{(folder / 'e2e.db').as_posix()}",
    IG_STORAGE_DIR=str(folder),
    IG_AUTH_REQUESTS_PER_MINUTE="1000",
    IG_LOG_LEVEL="WARNING",
)

import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.cli import create_admin  # noqa: E402
from app.main import create_app  # noqa: E402

account = json.loads(Path(__file__).with_name("account.json").read_text())
command.upgrade(Config(backend / "alembic.ini"), "head")
create_admin(account["username"], account["email"], "E2E Root", account["password"])
# Same proxy setting as scripts/dev.ps1.
uvicorn.run(create_app(), port=8100, log_config=None, proxy_headers=False)
