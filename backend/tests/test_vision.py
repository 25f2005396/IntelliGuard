"""The capture code, run directly."""

import io
import threading
import time

import cv2
import numpy as np
import pytest

from app.vision import protocol
from app.vision.camera import CameraConfig, CameraWorker, RateMeter
from app.vision.sources import Source, SourceError, fit_width, open_source
from tests.media import picture, write_video


class Recorder:
    def __init__(self):
        self.statuses, self.frames = [], []

    def send(self, header, payload=b""):
        self.statuses.append(header)

    def send_frame(self, header, jpeg):
        self.frames.append((header, jpeg))


def run_camera(source, seconds=None, fps=30, max_width=1280, watched=("preview",), backoff=0.05):
    outbox = Recorder()
    config = CameraConfig("c" * 8, 1, source, max_width, fps)
    worker = CameraWorker(config, outbox, first_backoff=backoff)
    worker.watched = frozenset(watched)
    worker.start()
    worker.join(seconds)
    worker.stop()
    worker.join(5)
    assert not worker.is_alive()
    return outbox


def states(outbox):
    result = []
    for s in outbox.statuses:
        if not result or result[-1] != (s["status"], s["error"]):
            result.append((s["status"], s["error"]))
    return result


def test_messages_survive_splitting_and_refuse_nonsense():
    class Trickle(io.BytesIO):
        def read(self, size=-1):
            return super().read(min(size, 3))

    data = protocol.encode({"a": 1}, b"\x00\xff" * 50) + protocol.encode({"b": "é"})
    stream = Trickle(data)
    assert protocol.read(stream) == ({"a": 1}, b"\x00\xff" * 50)
    assert protocol.read(stream) == ({"b": "é"}, b"")
    assert protocol.read(stream) is None
    assert protocol.read(io.BytesIO(data[:-1][:60])) is None
    with pytest.raises(ValueError, match="too large"):
        protocol.read(io.BytesIO(b"\xff" * 8))


def test_a_video_plays_once_at_its_own_speed(tmp_path):
    path = write_video(tmp_path / "v.avi", frames=20, fps=20)
    started = time.monotonic()
    outbox = run_camera(Source("video", path=str(path)), seconds=10)
    assert 0.8 < time.monotonic() - started < 2.5
    assert states(outbox) == [("connecting", None), ("online", None), ("ended", None)]
    assert len(outbox.frames) == 20
    image = cv2.imdecode(np.frombuffer(outbox.frames[5][1], np.uint8), cv2.IMREAD_COLOR)
    # The sixth picture, so frames arrive undamaged and in order.
    assert np.abs(image.astype(int) - picture(5)).mean() < 3


def test_a_looping_video_starts_again(tmp_path):
    path = write_video(tmp_path / "v.avi", frames=10, fps=20)
    outbox = run_camera(Source("video", path=str(path), loop=True), seconds=1.6)
    assert len(outbox.frames) > 20
    assert states(outbox)[-2:] == [("online", None), ("stopped", None)]


def test_target_fps_limits_processing_but_not_capture(tmp_path):
    path = write_video(tmp_path / "v.avi", frames=40, fps=20)
    outbox = run_camera(Source("video", path=str(path), loop=True), seconds=3, fps=5)
    assert 13 <= len(outbox.frames) <= 17
    metrics = [s for s in outbox.statuses if s.get("captured_fps")][-1]
    assert metrics["captured_fps"] == pytest.approx(20, abs=3)
    assert metrics["processed_fps"] == pytest.approx(5, abs=1)
    assert metrics["latency_ms"] > 0


def test_nothing_is_encoded_without_viewers(tmp_path):
    path = write_video(tmp_path / "v.avi", frames=10)
    assert run_camera(Source("video", path=str(path)), seconds=5, watched=()).frames == []


def test_frames_shrink_to_the_configured_width_and_never_grow(tmp_path):
    path = write_video(tmp_path / "v.avi", frames=3, size=(960, 540))
    outbox = run_camera(Source("video", path=str(path)), 5, watched=("preview", "full"))
    sizes = {h["variant"]: (h["width"], h["height"]) for h, _ in outbox.frames}
    assert sizes == {"preview": (640, 360), "full": (960, 540)}
    assert fit_width(np.zeros((10, 20, 3), np.uint8), 640).shape == (10, 20, 3)


@pytest.mark.parametrize(
    ("source", "code"),
    [
        (Source("video", path="missing.avi"), "file_unreadable"),
        (Source("network", url="rtsp://127.0.0.1:1/x"), "host_unreachable"),
        (Source("webcam", index=15), "device_unavailable"),
    ],
)
def test_failures_have_specific_codes(source, code):
    with pytest.raises(SourceError) as error:
        open_source(source)
    assert error.value.code == code


def test_an_http_camera_streams():
    """Many IP cameras and phone apps offer motion JPEG over HTTP."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Camera(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                for step in range(1000):
                    jpeg = cv2.imencode(".jpg", picture(step))[1].tobytes()
                    head = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}"
                    self.wfile.write(head.encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                    time.sleep(0.05)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Camera)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/video"
    outbox = run_camera(Source("network", url=url), seconds=6)
    server.shutdown()
    assert ("online", None) in states(outbox)
    assert len(outbox.frames) > 20


def test_a_file_that_appears_later_is_picked_up(tmp_path):
    path = tmp_path / "late.avi"
    timer = threading.Timer(0.4, lambda: write_video(path, frames=5))
    timer.start()
    outbox = run_camera(Source("video", path=str(path)), seconds=8)
    assert ("reconnecting", "file_unreadable") in states(outbox)
    assert states(outbox)[-1] == ("ended", None)


def test_a_webcam_whose_grab_does_not_wait_is_read_at_its_real_speed(monkeypatch):
    """Regression: DirectShow grabs return at once, which showed 30,000 fps and used a full core."""
    from app.vision import camera

    class DirectShowLike:
        def get(self, _):
            return 0.0

        def grab(self):
            return True

        def retrieve(self):
            time.sleep(0.05)
            return True, picture(1)

        def release(self):
            pass

    monkeypatch.setattr(camera, "open_source", lambda _: (DirectShowLike(), picture(0)))
    outbox = run_camera(Source("webcam", index=0), seconds=3, fps=5)
    metrics = [s for s in outbox.statuses if s.get("captured_fps")][-1]
    assert metrics["captured_fps"] == pytest.approx(20, abs=4)
    assert metrics["processed_fps"] == pytest.approx(5, abs=1.5)


def test_rate_meter():
    meter = RateMeter(window=5)
    for i in range(100):
        meter.tick(i / 10)
    assert meter.rate(9.9) == pytest.approx(10)
    assert meter.rate(60) == 0
