"""Starts the real API on port 8100 with a fresh database for the browser tests."""

import json
import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

backend = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(backend))
for old in Path(tempfile.gettempdir()).glob("intelliguard-e2e-*"):
    shutil.rmtree(old, ignore_errors=True)
folder = Path(tempfile.mkdtemp(prefix="intelliguard-e2e-"))
os.environ.update(
    IG_ENVIRONMENT="test",
    IG_SECRET_KEY=secrets.token_urlsafe(48),
    IG_DATABASE_URL=f"sqlite:///{(folder / 'e2e.db').as_posix()}",
    IG_STORAGE_DIR=str(folder),
    IG_AUTH_REQUESTS_PER_MINUTE="1000",
    IG_LOG_LEVEL="WARNING",
)

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.cli import create_admin  # noqa: E402
from app.main import create_app  # noqa: E402


def write_footage(path: Path, frames: int, size: tuple[int, int], grain: int) -> None:
    """A bright square that moves. Grain makes the file large."""
    width, height = size
    noise = np.random.default_rng(1)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), 20, size)
    for step in range(frames):
        frame = np.full((height, width, 3), 60, np.uint8)
        if grain:
            frame = noise.integers(0, grain, frame.shape, np.uint8)
        left = step * 16 % (width - 100)
        frame[100:200, left : left + 100] = (40, 200, 240)
        writer.write(frame)
    writer.release()


footage = Path(__file__).resolve().parents[2] / ".cache" / "e2e"
footage.mkdir(parents=True, exist_ok=True)
write_footage(footage / "small.avi", 100, (640, 360), 0)
write_footage(footage / "large.avi", 40, (1280, 720), 255)

account = json.loads(Path(__file__).with_name("account.json").read_text())
command.upgrade(Config(backend / "alembic.ini"), "head")
create_admin(account["username"], account["email"], "E2E Root", account["password"])
# Same proxy setting as scripts/dev.ps1.
uvicorn.run(create_app(), port=8100, log_config=None, proxy_headers=False)
