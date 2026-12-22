"""Starts the real API on port 8100 with a fresh database for the browser tests."""

import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
from base64 import b64encode
from contextlib import suppress
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path

backend = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(backend))
for old in Path(tempfile.gettempdir()).glob("intelliguard-e2e-*"):
    shutil.rmtree(old, ignore_errors=True)
folder = Path(tempfile.mkdtemp(prefix="intelliguard-e2e-"))
from tests.mail import MailServer  # noqa: E402

mail = MailServer(Path(__file__).resolve().parents[2] / ".cache" / "e2e" / "mails.txt")
os.environ.update(
    IG_SMTP_HOST="127.0.0.1",
    IG_SMTP_PORT=str(mail.port),
    IG_SMTP_SECURITY="none",
    IG_PUBLIC_URL="http://localhost:3100",
    IG_ENVIRONMENT="test",
    IG_SECRET_KEY=secrets.token_urlsafe(48),
    IG_DATABASE_URL=f"sqlite:///{(folder / 'e2e.db').as_posix()}",
    IG_STORAGE_DIR=str(folder),
    IG_AUTH_REQUESTS_PER_MINUTE="1000",
    IG_LOG_LEVEL="WARNING",
    IG_ANALYTICS_MIN_TRACKS="1",
)

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.cli import create_admin  # noqa: E402
from app.database.base import utcnow  # noqa: E402
from app.database.session import new_session  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import SystemSample  # noqa: E402
from app.research.imports import simulated_movement  # noqa: E402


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


def write_street(path: Path) -> None:
    """The camera pans to and fro over a photo with people and a bus, which YOLO comes with."""
    library = Path(find_spec("ultralytics").submodule_search_locations[0])
    photo = cv2.resize(cv2.imread(str(library / "assets" / "bus.jpg")), (1080, 1440))[480:1200]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), 10, (960, 720))
    for step in range(120):
        left = 2 * min(step, 120 - step)
        writer.write(photo[:, left : left + 960])
    writer.release()


footage = Path(__file__).resolve().parents[2] / ".cache" / "e2e"
footage.mkdir(parents=True, exist_ok=True)
write_footage(footage / "small.avi", 100, (640, 360), 0)
write_footage(footage / "large.avi", 40, (1280, 720), 255)
write_street(footage / "street.avi")
library = Path(find_spec("ultralytics").submodule_search_locations[0])
# The right half of the photo shows one person.
cv2.imwrite(
    str(footage / "portrait.jpg"), cv2.imread(str(library / "assets" / "zidane.jpg"))[:, 640:]
)

sheet = np.full((800, 1200, 3), 245, np.uint8)
for box in ((60, 60, 560, 740), (560, 60, 1140, 400), (560, 400, 1140, 740)):
    cv2.rectangle(sheet, box[:2], box[2:], (90, 90, 90), 8)
cv2.imwrite(str(footage / "plan.png"), sheet)


def write_datasets(root: Path) -> None:
    """Two photos with known objects, and simulated movement."""
    photos = {
        ("test", "bus"): [
            ("0", 48, 398, 245, 902),
            ("0", 669, 392, 809, 877),
            ("0", 221, 405, 344, 857),
            ("1", 17, 231, 801, 768),
        ],
        ("val", "zidane"): [("0", 743, 48, 1141, 714), ("0", 122, 197, 1111, 711)],
    }
    for (split, name), objects in photos.items():
        for kind in ("images", "labels"):
            (root / "photos" / kind / split).mkdir(parents=True, exist_ok=True)
        height, width = cv2.imread(str(library / "assets" / f"{name}.jpg")).shape[:2]
        shutil.copy(library / "assets" / f"{name}.jpg", root / "photos" / "images" / split)
        rows = [
            f"{c} {(a + e) / 2 / width} {(b + f) / 2 / height} {(e - a) / width} {(f - b) / height}"
            for c, a, b, e, f in objects
        ]
        (root / "photos" / "labels" / split / f"{name}.txt").write_text("\n".join(rows))
    (root / "photos" / "classes.txt").write_text("person\nbus\n")
    simulated_movement(root / "simulated-movement")


write_datasets(folder / "datasets")
account = json.loads(Path(__file__).with_name("account.json").read_text())
command.upgrade(Config(backend / "alembic.ini"), "head")


def write_history() -> None:
    """Readings of six hours, because the first real one comes after a minute."""
    with new_session() as db:
        for minutes in range(1, 360):
            if 100 < minutes < 130:
                continue  # As if the server had been off.
            wave = np.sin(minutes / 25)
            db.add(
                SystemSample(
                    observed_at=utcnow() - timedelta(minutes=minutes),
                    cpu_percent=30 + 12 * wave,
                    memory_percent=61,
                    storage_percent=40,
                    gpu_percent=45 + 20 * wave,
                    gpu_memory_percent=22,
                    database_ms=0.2,
                    cameras_enabled=4,
                    cameras_online=3 if minutes < 20 else 4,
                    analysed_fps=40 + 4 * wave,
                    skipped_fps=2,
                    inference_ms=31 + 3 * wave,
                    queued=0,
                    connections=2,
                    request_p95_ms=24 + 6 * wave,
                    alert_p95_ms=210 + 40 * wave if minutes % 60 < 20 else None,
                    errors=int(minutes == 200),
                    process_bytes=180_000_000,
                )
            )
        db.commit()


class NetworkCamera(BaseHTTPRequestHandler):
    """Sends pictures without end like an IP camera (MJPEG over HTTP), and asks for a password."""

    def do_GET(self) -> None:
        if self.headers.get("Authorization") != "Basic " + b64encode(b"viewer:e2e-camera").decode():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="camera"')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=picture")
        self.end_headers()
        video = cv2.VideoCapture(str(footage / "street.avi"))
        with suppress(OSError):  # The other side hung up.
            while True:
                read, picture = video.read()
                if not read:
                    video.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                data = cv2.imencode(".jpg", picture)[1].tobytes()
                head = (
                    f"--picture\r\nContent-Type: image/jpeg\r\nContent-Length: {len(data)}\r\n\r\n"
                )
                self.wfile.write(head.encode() + data + b"\r\n")
                time.sleep(0.1)

    def log_message(self, *_: object) -> None:
        pass


cameras = ThreadingHTTPServer(("127.0.0.1", 8101), NetworkCamera)
threading.Thread(target=cameras.serve_forever, daemon=True).start()
write_history()
create_admin(account["username"], account["email"], "E2E Root", account["password"])
# Same proxy setting as scripts/dev.ps1.
uvicorn.run(create_app(), port=8100, log_config=None, proxy_headers=False)
