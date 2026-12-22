"""Detection service, track history and the real model."""

import subprocess
import sys
import threading
import time
import uuid
from datetime import timedelta
from importlib.util import find_spec
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import BACKEND_DIR, get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import TrackedObject, TrackingSession
from app.services import tracking_service
from app.vision import detector as detector_module
from app.vision.camera import CameraConfig, CameraWorker, DetectionConfig
from app.vision.detector import DetectionService, DetectorError, YoloDetector
from app.vision.models import DEFAULT_MODEL, MODELS
from app.vision.sources import Source
from app.vision.tracker import Detection
from tests.conftest import error_code
from tests.media import write_video
from tests.test_cameras import add_camera, upload, wait_for

CONFIG = {"model": "fake", "path": "x", "sha256": "x", "device": "cpu"}
FRAME = np.zeros((100, 200, 3), np.uint8)


class FakeDetector:
    device = "Test"

    def __init__(self, seconds=0.0):
        self.batches, self.seconds, self.closed = [], seconds, False

    def detect(self, frames):
        time.sleep(self.seconds)
        self.batches.append(len(frames))
        return [[square(f)] if f.max() > 150 else [] for f in frames]

    def close(self):
        self.closed = True


def square(frame):
    """Finds the bright square of the test footage, as a person."""
    ys, xs = np.nonzero(frame[:, :, 1] > 150)
    box = np.array([xs.min(), ys.min(), xs.max(), ys.max()], float)
    return Detection(box, 0.9, "person")


@pytest.fixture
def service():
    reports = []
    made = []

    def make(load, config=CONFIG):
        service = DetectionService(reports.append, load)
        service.configure(config)
        made.append(service)
        service.reports = reports
        return service

    return make


def states(service):
    return [(r["state"], r.get("error")) for r in service.reports]


def offer_until(service, condition, camera="a", deliver=lambda *a: None):
    def attempt():
        service.submit(camera, FRAME, time.time(), deliver)
        return condition()

    return wait_for(attempt)


# The shared service


def test_cameras_share_batches_and_slow_detection_skips_pictures(service):
    fake = FakeDetector(seconds=0.05)
    shared = service(lambda _: fake)
    offer_until(shared, lambda: ("ready", None) in states(shared))
    results = {camera: [] for camera in "abcd"}
    started = time.time()
    while time.time() - started < 2.5:
        for camera, times in results.items():
            shared.submit(
                camera, FRAME, time.time(), lambda f, at, s, times=times: times.append(at)
            )
        time.sleep(0.01)
    assert max(fake.batches) == 4
    counts = [len(times) for times in results.values()]
    assert min(counts) > 20 and max(counts) - min(counts) <= 2  # Every camera gets its turn.
    for times in results.values():
        assert times == sorted(times)
    metrics = wait_for(lambda: [r for r in shared.reports if r.get("inference_ms")])[-1]
    assert metrics["inference_ms"] == pytest.approx(50, abs=20)
    assert metrics["skipped_per_second"] > 100


def test_failures_are_reported_and_retried(service, monkeypatch):
    monkeypatch.setattr(detector_module, "RETRY_AFTER", 0.2)
    attempts = []

    def load(_):
        attempts.append(1)
        if len(attempts) == 1:
            raise DetectorError("model_missing")
        if len(attempts) == 2:
            raise RuntimeError("odd")
        return FakeDetector()

    shared = service(load)
    offer_until(shared, lambda: ("ready", None) in states(shared))
    assert states(shared)[:6] == [
        ("loading", None),
        ("failed", "model_missing"),
        ("loading", None),
        ("failed", "load_failed"),
        ("loading", None),
        ("ready", None),
    ]


def test_an_error_during_detection_reloads_and_one_bad_receiver_is_harmless(service, monkeypatch):
    monkeypatch.setattr(detector_module, "RETRY_AFTER", 0.1)
    broken = FakeDetector()
    broken.detect = lambda frames: 1 / 0
    detectors = [broken, FakeDetector()]
    shared = service(lambda _: detectors.pop(0))
    seen = threading.Event()

    def deliver(*_):
        seen.set()
        raise ValueError

    offer_until(shared, seen.is_set, deliver=deliver)
    assert broken.closed and ("failed", "inference_failed") in states(shared)
    seen.clear()
    offer_until(shared, seen.is_set, deliver=deliver)


def test_changing_the_model_replaces_it_while_running(service):
    made = {}

    def load(config):
        made[config["model"]] = FakeDetector()
        return made[config["model"]]

    shared = service(load)
    offer_until(shared, lambda: made.get("fake") and made["fake"].batches)
    shared.configure(CONFIG | {"model": "other"})
    offer_until(shared, lambda: made.get("other") and made["other"].batches)
    assert made["fake"].closed


def test_a_model_file_must_be_the_published_one(tmp_path):
    with pytest.raises(DetectorError) as error:
        YoloDetector(tmp_path / "none.pt", "0")
    assert error.value.code == "model_missing"
    (tmp_path / "fake.pt").write_bytes(b"not a model")
    with pytest.raises(DetectorError) as error:
        YoloDetector(tmp_path / "fake.pt", MODELS[DEFAULT_MODEL].sha256)
    assert error.value.code == "model_changed"


# One camera


class Outbox:
    def __init__(self):
        self.tracks, self.statuses, self.frames = [], [], []

    def send(self, header, payload=b""):
        (self.tracks if header["type"] == "tracks" else self.statuses).append(header)

    def send_frame(self, header, jpeg):
        self.frames.append(header)


def run(tmp_path, service, seconds, *, frames=40, classes=("person",), fps=10):
    path = write_video(tmp_path / "v.avi", frames=frames, fps=20)
    shared = service(lambda _: FakeDetector())
    offer_until(shared, lambda: ("ready", None) in states(shared), camera="warm-up")
    outbox = Outbox()
    config = CameraConfig(
        "c" * 8,
        1,
        Source("video", path=str(path), loop=True),
        1280,
        20,
        DetectionConfig(fps, 0.5, frozenset(classes)),
    )
    worker = CameraWorker(config, outbox, detector=shared)
    worker.watched = frozenset({"preview"})
    worker.start()
    worker.join(seconds)
    worker.stop()
    worker.join(5)
    return outbox


def test_tracks_match_the_pictures_they_belong_to(tmp_path, service):
    outbox = run(tmp_path, service, 1.8)
    assert 14 <= len(outbox.tracks) <= 20  # 10 a second, although the video has 20.
    times = {f["captured_at"] for f in outbox.frames}
    assert all(t["captured_at"] in times for t in outbox.tracks)
    track = outbox.tracks[-1]["tracks"][0]
    assert track["number"] == 1 and track["class_name"] == "person"
    x1, y1, x2, y2 = track["box"]
    assert (y1, y2) == (pytest.approx(100 / 240, abs=0.03), pytest.approx(140 / 240, abs=0.03))
    assert 0 <= x1 < x2 <= 1
    metrics = [s for s in outbox.statuses if s.get("detection_fps")]
    assert not metrics or metrics[-1]["detection_fps"] == pytest.approx(10, abs=2)


def test_a_restarting_video_starts_new_tracks_in_the_same_session(tmp_path, service):
    outbox = run(tmp_path, service, 3.2, frames=20)
    assert len({t["session_id"] for t in outbox.tracks}) == 1
    numbers = [t["number"] for m in outbox.tracks for t in m["tracks"]]
    assert numbers == sorted(numbers) and numbers[-1] >= 3


def test_unwanted_classes_are_dropped(tmp_path, service):
    outbox = run(tmp_path, service, 1, classes=("car",))
    assert outbox.tracks and all(m["tracks"] == [] for m in outbox.tracks)


# History


def seen(camera, session, at, *numbers, x=0.5, lost=False, first=None):
    return {
        "camera_id": camera["id"],
        "session_id": session.hex,
        "captured_at": at,
        "tracks": [
            {
                "number": n,
                "class_name": "person",
                "confidence": 0.8,
                "box": [x - 0.05, 0.2, x + 0.05, 0.6],
                "lost": lost,
                "first_seen": first or at,
                "last_seen": at,
            }
            for n in numbers
        ],
    }


@pytest.fixture
def camera(admin):
    return add_camera(admin, {"kind": "webcam", "index": 9})


def history(admin, camera, **params):
    return admin("GET", f"/cameras/{camera['id']}/tracks", params=params).json()


def test_history_follows_a_track_from_start_to_end(app, admin, camera):
    recorder, session, start = app.state.runtime.tracks, uuid.uuid4(), time.time() - 60
    for i in range(50):
        recorder.observe(
            seen(camera, session, start + i / 10, 1, x=0.1 + i / 100, first=start), "m"
        )
        if i == 20:
            recorder.flush()
            assert history(admin, camera)["items"][0]["status"] == "active"
    recorder.observe(seen(camera, session, start + 5, 1, lost=True, first=start), "m")
    recorder.flush()
    assert history(admin, camera)["items"][0]["status"] == "lost"
    recorder.observe(seen(camera, session, start + 7), "m")
    recorder.flush()
    (track,) = history(admin, camera)["items"]
    assert (track["status"], track["track_number"], track["best_confidence"]) == ("ended", 1, 0.8)
    assert track["path"][0] == [0, 0.1, 0.6]
    assert track["path"][-1][1] == pytest.approx(0.59, abs=0.03)
    assert 15 <= len(track["path"]) <= 26  # Thinned out, not one point per picture.
    assert history(admin, camera, class_name="car")["total"] == 0
    with new_session() as db:
        assert db.scalars(select(TrackingSession)).one().model == "m"


def test_paths_stay_bounded(app, admin, camera):
    recorder, session, start = app.state.runtime.tracks, uuid.uuid4(), time.time() - 5000
    for i in range(1500):
        recorder.observe(seen(camera, session, start + i, 1, x=0.1 + i % 9 / 10, first=start), "m")
    recorder.flush()
    path = history(admin, camera)["items"][0]["path"]
    assert len(path) <= 300 and path[0][0] == 0 and path[-1][0] > 1450


def test_stopping_the_camera_or_a_new_connection_ends_tracks(app, admin, camera):
    recorder = app.state.runtime.tracks
    recorder.observe(seen(camera, uuid.uuid4(), time.time(), 1), "m")
    recorder.observe(seen(camera, uuid.uuid4(), time.time(), 1), "m")
    recorder.end_camera(camera["id"])
    recorder.flush()
    assert [t["status"] for t in history(admin, camera)["items"]] == ["ended", "ended"]
    with new_session() as db:
        assert all(s.ended_at for s in db.scalars(select(TrackingSession)))


def test_a_deleted_camera_does_not_stop_history_for_others(app, admin, camera):
    recorder = app.state.runtime.tracks
    other = add_camera(admin, {"kind": "webcam", "index": 10}, "Other")
    recorder.observe(seen(camera, uuid.uuid4(), time.time(), 1), "m")
    recorder.flush()
    gone = uuid.uuid4()
    recorder.observe(seen(other, gone, time.time(), 1), "m")
    assert admin("DELETE", f"/cameras/{other['id']}").status_code == 204
    recorder.observe(seen(other, gone, time.time(), 1), "m")
    recorder.observe(seen(camera, uuid.uuid4(), time.time(), 2), "m")
    recorder.flush()
    assert history(admin, camera)["total"] == 2
    admin("DELETE", f"/cameras/{camera['id']}")
    with new_session() as db:
        assert db.scalars(select(TrackedObject)).all() == []


def test_old_tracks_are_removed_and_interrupted_ones_closed(app, admin, camera):
    recorder = app.state.runtime.tracks
    old = time.time() - timedelta(days=8).total_seconds()
    recorder.observe(seen(camera, uuid.uuid4(), old, 1), "m")
    recorder.end_camera(camera["id"])
    recorder.observe(seen(camera, uuid.uuid4(), time.time(), 2), "m")
    recorder.flush()
    with new_session() as db:
        for session in db.scalars(select(TrackingSession).where(TrackingSession.ended_at != None)):  # noqa: E711
            session.ended_at = utcnow() - timedelta(days=8)
        db.commit()
        tracking_service.close_interrupted(db)
        tracking_service.purge(db)
        assert len(db.scalars(select(TrackingSession)).all()) == 1
    (track,) = history(admin, camera)["items"]
    assert (track["track_number"], track["status"]) == (2, "ended")


# Settings


def test_detection_options_are_validated_saved_and_audited(admin):
    camera = add_camera(admin, {"kind": "webcam", "index": 9}, detection={})
    assert camera["detection"] == {
        "enabled": True,
        "fps": 10,
        "confidence": 0.4,
        "classes": ["person"],
        "pose": False,
        "faces": False,
    }
    path = f"/cameras/{camera['id']}"
    for wrong in ({"confidence": 0.05}, {"classes": []}, {"classes": ["face"]}, {"fps": 0}):
        assert admin("PUT", path, json={"name": "Gate", "detection": wrong}).status_code == 422
    options = {"classes": ["car", "person", "car"], "confidence": 0.6}
    edited = admin("PUT", path, json={"name": "Gate", "detection": options}).json()
    assert edited["detection"]["classes"] == ["person", "car"]
    entry = admin("GET", "/audit-logs", params={"action": "cameras.update"}).json()["items"][0]
    assert entry["details"]["detection_confidence"] == {"from": 0.4, "to": 0.6}


def test_only_known_and_installed_models_can_be_chosen(admin, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "models_dir", tmp_path)
    assert not any(m["installed"] for m in admin("GET", "/models").json())
    response = admin("PATCH", "/settings", json={"detection_model": "../evil"})
    assert error_code(response) == "validation_error"
    assert admin("PATCH", "/settings", json={"detection_model": "yolo26n"}).status_code == 409
    (tmp_path / "yolo26n.pt").write_bytes(b"x")
    saved = admin("PATCH", "/settings", json={"detection_model": "yolo26n"}).json()
    assert saved["detection_model"] == "yolo26n"


# The real model, one test at a time because they share the GPU

MODEL = MODELS[DEFAULT_MODEL]
MODELS_DIR = get_settings().models_dir
needs_model = pytest.mark.skipif(
    not (MODELS_DIR / MODEL.filename).is_file(),
    reason="the model is not installed: python -m app.cli download-model",
)


def street():
    """A photo with a bus and four people, which comes with Ultralytics."""
    # Found without importing the library, which would use the settings of other projects.
    folder = find_spec("ultralytics").submodule_search_locations[0]
    return cv2.imread(str(Path(folder) / "assets" / "bus.jpg"))


@pytest.mark.xdist_group("model")
@needs_model
def test_the_yolo_library_sends_nothing_out():
    """By default it reports usage to Google Analytics and shares settings between projects."""
    code = (
        "import sys, pathlib; from app.vision.detector import YoloDetector;"
        "YoloDetector(pathlib.Path(sys.argv[1]), sys.argv[2], 'cpu');"
        "from ultralytics.utils import ONLINE, SETTINGS_FILE, events;"
        "print(ONLINE, events.events.enabled, pathlib.Path(SETTINGS_FILE).is_relative_to("
        "pathlib.Path(sys.argv[1]).parent))"
    )
    arguments = [sys.executable, "-c", code, str(MODELS_DIR / MODEL.filename), MODEL.sha256]
    result = subprocess.run(arguments, cwd=BACKEND_DIR, capture_output=True, text=True)
    assert result.stdout.split()[-3:] == ["False", "False", "True"], result.stderr


@pytest.mark.parametrize("device", ["auto", "cpu"])
@pytest.mark.xdist_group("model")
@needs_model
def test_the_real_model_finds_people_and_a_bus(device):
    detector = YoloDetector(MODELS_DIR / MODEL.filename, MODEL.sha256, device)
    assert Image.open.__module__ == "PIL.Image"  # The library must not replace it for all.
    empty, found = detector.detect([np.full((480, 640, 3), 90, np.uint8), street()])
    # Another number and shape of pictures must not cause a pause of seconds.
    wide = cv2.resize(street()[300:760], (1280, 720))
    started = time.monotonic()
    results = detector.detect([wide, street(), wide, wide, wide])
    assert time.monotonic() - started < 3
    assert len(results) == 5 and all(any(d.class_name == "person" for d in r) for r in results)
    detector.close()
    strong = [d for d in found if d.confidence >= 0.4]
    assert [d.class_name for d in strong].count("person") in (3, 4)
    (bus,) = [d for d in strong if d.class_name == "bus"]
    assert bus.box == pytest.approx([20, 230, 805, 750], abs=30)
    assert [d for d in empty if d.confidence >= 0.4] == []


@pytest.mark.xdist_group("model")
@needs_model
def test_people_are_tracked_from_camera_to_browser(app, client, admin, tmp_path):
    """The camera pans over the photo, through the real process, model, database and WebSocket."""
    photo = cv2.resize(street(), (1080, 1440))[480:1200]
    path = tmp_path / "pan.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), 10, (960, 720))
    for i in range(60):
        writer.write(photo[:, 2 * i : 2 * i + 960])
    writer.release()
    video = upload(admin, path).json()
    camera = add_camera(
        admin,
        {"kind": "video", "video_id": video["id"], "loop": False},
        detection={"classes": ["person", "bus"]},
        target_fps=10,
    )
    token = admin.http.headers["Authorization"].removeprefix("Bearer ")
    pictures, detector_states = [], []
    with client.websocket_connect("/api/v1/ws") as socket:
        socket.send_json({"token": token})
        socket.send_text("nonsense")
        socket.send_json({"watch": [camera["id"]]})
        admin("POST", f"/cameras/{camera['id']}/connect")
        while True:
            update = socket.receive_json()
            if update["channel"] == "detector.status":
                detector_states.append(update["data"]["state"])
                if update["data"]["state"] == "ready" and len(detector_states) < 4:
                    # The model loaded while the video played, so play it again from the start.
                    admin("POST", f"/cameras/{camera['id']}/connect")
                    pictures.clear()
            elif update["channel"] == "camera.tracks":
                pictures.append(update["data"])
            elif (
                update["channel"] == "camera.status"
                and update["type"] == "update"
                and update["data"]["status"] == "ended"
                and pictures
            ):
                break
    assert detector_states[:3] == ["idle", "loading", "ready"]
    last = pictures[-1]["tracks"]
    assert {t["class_name"] for t in last} == {"person", "bus"}
    people = {t["number"] for t in pictures[5]["tracks"] if t["class_name"] == "person"}
    assert len(people) >= 3
    # Nobody gets a new number while the camera moves.
    assert len(people & {t["number"] for t in last}) >= len(people) - 1
    app.state.runtime.tracks.flush()
    rows = history(admin, camera)["items"]
    assert rows and all(r["status"] == "ended" for r in rows)
    status = admin("GET", "/system/status").json()["vision"]["detector"]
    assert status["state"] == "ready" and status["model"] == DEFAULT_MODEL
