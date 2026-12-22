"""Captures one camera on its own thread, reconnecting when it fails."""

import itertools
import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np

from app.vision.sources import Source, SourceError, fit_width, open_source, to_jpeg
from app.vision.tracker import ByteTracker, Detection, Track

logger = logging.getLogger("intelliguard.vision")

METRICS_INTERVAL = 2.0
MAX_BACKOFF = 30.0
# variant -> (width limit, JPEG quality)
VARIANTS: dict[str, tuple[int, int]] = {"preview": (640, 70), "full": (1920, 82)}


class Outbox(Protocol):
    def send(self, header: dict[str, Any], payload: bytes = b"") -> None: ...
    def send_frame(self, header: dict[str, Any], jpeg: bytes) -> None: ...


class DetectionQueue(Protocol):
    def submit(
        self,
        camera_id: str,
        frame: np.ndarray,
        captured_at: float,
        deliver: Callable[[list[Detection], float, tuple[int, int]], None],
        pose: bool = False,
    ) -> None: ...


class CloserLook(Protocol):
    def wants_pose(self, camera_id: str) -> bool: ...
    def offer(
        self, camera_id: str, session_id: str, frame: np.ndarray, tracks: list[Track], at: float
    ) -> None: ...


class PictureBuffer(Protocol):
    def add(self, camera_id: str, frame: np.ndarray, captured_at: float) -> None: ...


@dataclass(frozen=True)
class DetectionConfig:
    fps: int
    confidence: float
    classes: frozenset[str]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DetectionConfig:
        return cls(data["fps"], data["confidence"], frozenset(data["classes"]))


@dataclass(frozen=True)
class CameraConfig:
    camera_id: str
    # Changes with every start, so late messages from an earlier run can be ignored.
    run_id: int
    source: Source
    max_width: int
    target_fps: int
    detection: DetectionConfig | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CameraConfig:
        detection = data.get("detection")
        return cls(
            **{
                **data,
                "source": Source.from_dict(data["source"]),
                "detection": DetectionConfig.from_dict(detection) if detection else None,
            }
        )


class RateMeter:
    """Events per second over the last few seconds."""

    def __init__(self, window: float = 5.0) -> None:
        self._window = window
        self._times: deque[float] = deque()

    def tick(self, now: float) -> None:
        self._times.append(now)

    def rate(self, now: float) -> float:
        while self._times and self._times[0] < now - self._window:
            self._times.popleft()
        if len(self._times) < 2:
            return 0.0
        return (len(self._times) - 1) / max(now - self._times[0], 1e-6)


class _Tracking:
    """Sends pictures of one camera to the detector and turns the answers into tracks."""

    def __init__(
        self,
        camera: CameraConfig,
        config: DetectionConfig,
        detector: DetectionQueue,
        outbox: Outbox,
        analyst: CloserLook | None = None,
    ) -> None:
        self._analyst = analyst
        self._camera = camera
        self._config = config
        self._detector = detector
        self._outbox = outbox
        self._next_due = 0.0
        self._rate = RateMeter()
        self._delay_ms = 0.0
        self.begin_session()

    def begin_session(self) -> None:
        """Numbers start again after every connection, because continuity cannot be known."""
        self._session_id = uuid.uuid4().hex
        self._numbers = itertools.count(1)
        self.scene_changed()

    def scene_changed(self) -> None:
        """Forget current tracks, for example when a looping video starts again."""
        self._tracker = ByteTracker(self._config.confidence, self._numbers)

    def offer(self, frame: np.ndarray, captured_at: float) -> None:
        now = time.monotonic()
        # Half a millisecond of tolerance, so equal rates do not miss every other picture.
        if now < self._next_due - 0.0005:
            return
        self._next_due = max(self._next_due + 1 / self._config.fps, now)
        tracker, session_id = self._tracker, self._session_id

        def deliver(found: list[Detection], captured_at: float, shape: tuple[int, int]) -> None:
            """Runs on the detector thread, in the order in which pictures were offered."""
            if tracker is self._tracker:
                wanted = [d for d in found if d.class_name in self._config.classes]
                tracks = tracker.update(wanted, captured_at)
                self._send(tracks, session_id, captured_at, shape)
                if self._analyst:
                    self._analyst.offer(
                        self._camera.camera_id, session_id, frame, tracks, captured_at
                    )

        pose = bool(self._analyst and self._analyst.wants_pose(self._camera.camera_id))
        self._detector.submit(self._camera.camera_id, frame, captured_at, deliver, pose)

    def _send(
        self,
        tracks: list[Track],
        session_id: str,
        captured_at: float,
        shape: tuple[int, int],
    ) -> None:
        size = np.array([shape[1], shape[0]] * 2)
        self._rate.tick(time.monotonic())
        delay = (time.time() - captured_at) * 1000
        self._delay_ms = delay if not self._delay_ms else self._delay_ms * 0.9 + delay * 0.1
        self._outbox.send(
            {
                "type": "tracks",
                "camera_id": self._camera.camera_id,
                "run_id": self._camera.run_id,
                "session_id": session_id,
                "captured_at": captured_at,
                "size": [shape[1], shape[0]],
                "tracks": [
                    {
                        "number": t.number,
                        "class_name": t.class_name,
                        "confidence": round(t.confidence, 3),
                        # Fractions of the picture, so they fit every video size.
                        "box": [round(float(v), 4) for v in np.clip(t.box / size, 0, 1)],
                        "lost": t.lost,
                        "first_seen": t.first_seen,
                        "last_seen": t.last_seen,
                        "pose": _joints(t, shape),
                    }
                    for t in tracks
                ],
            }
        )

    def metrics(self, now: float) -> dict[str, float]:
        rate = self._rate.rate(now)
        return {"detection_fps": round(rate, 1), "detection_delay_ms": round(self._delay_ms, 1)}


def _joints(track: Track, shape: tuple[int, int]) -> list[list[float]] | None:
    if track.keypoints is None or track.lost:
        return None
    scaled = track.keypoints / np.array([shape[1], shape[0], 1])
    return [[round(float(v), 4) for v in joint] for joint in scaled]


class CameraWorker(threading.Thread):
    def __init__(
        self,
        config: CameraConfig,
        outbox: Outbox,
        predecessor: threading.Thread | None = None,
        first_backoff: float = 1.0,
        detector: DetectionQueue | None = None,
        recorder: PictureBuffer | None = None,
        analyst: CloserLook | None = None,
    ) -> None:
        super().__init__(name=f"camera-{config.camera_id[:8]}", daemon=True)
        self.config = config
        self.watched: frozenset[str] = frozenset()
        self.latest: np.ndarray | None = None
        self._outbox = outbox
        self._predecessor = predecessor
        self._first_backoff = first_backoff
        self._stopping = threading.Event()
        self._sequence = 0
        self._recorder = recorder
        self._tracking = (
            _Tracking(config, config.detection, detector, outbox, analyst)
            if detector and config.detection
            else None
        )

    def stop(self) -> None:
        self._stopping.set()

    def run(self) -> None:
        if self._predecessor:
            # A webcam can be opened again only after the previous run lets go of it.
            self._predecessor.join(timeout=20)
        backoff, status = self._first_backoff, "connecting"
        self._report(status)
        while not self._stopping.is_set():
            capture = None
            try:
                capture, frame = open_source(self.config.source)
                self._report("online", width=frame.shape[1], height=frame.shape[0])
                backoff = self._first_backoff
                if self._tracking:
                    self._tracking.begin_session()
                self._capture_until_stopped(capture, frame)
                if not self._stopping.is_set():
                    self._report("ended")
                    return
            except SourceError as error:
                code = error.code
            except Exception as error:  # A fault in one camera must not end the others.
                # Only the type is logged, because the message could contain the stream address.
                logger.error("camera failed: %s", type(error).__name__)
                code = "internal_error"
            finally:
                self.latest = None
                if capture is not None:
                    capture.release()
            if self._stopping.is_set():
                break
            self._report("reconnecting", error=code)
            self._stopping.wait(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF)
        self._report("stopped")

    def _capture_until_stopped(self, capture: cv2.VideoCapture, frame: np.ndarray) -> None:
        """Return when stopped, or when a file that does not loop has finished."""
        source = self.config.source
        native_fps = capture.get(cv2.CAP_PROP_FPS)
        native_fps = native_fps if 1 <= native_fps <= 240 else 25.0
        interval = 1 / self.config.target_fps
        captured, processed = RateMeter(), RateMeter()
        latency = 0.0
        next_due = file_clock = last_report = time.monotonic()
        frames_in_pass = 1
        current: np.ndarray | None = frame

        while not self._stopping.is_set():
            now = time.monotonic()
            captured.tick(now)
            # Every frame is grabbed, so none go stale in a buffer, but only some are processed.
            if now >= next_due:
                if current is None:
                    ok, current = capture.retrieve()
                    if not ok:
                        raise SourceError("read_failed")
                self._process(current, time.time())
                processed.tick(now)
                spent = (time.monotonic() - now) * 1000
                latency = spent if latency == 0 else latency * 0.9 + spent * 0.1
                # After a delay, carry on from now instead of rushing to catch up.
                next_due = max(next_due + interval, now)
            current = None
            if now - last_report >= METRICS_INTERVAL:
                last_report = now
                self._report(
                    "online",
                    width=frame.shape[1],
                    height=frame.shape[0],
                    captured_fps=round(captured.rate(now), 1),
                    processed_fps=round(processed.rate(now), 1),
                    latency_ms=round(latency, 1),
                    **(self._tracking.metrics(now) if self._tracking else {}),
                )

            if not source.is_live:
                file_clock = max(file_clock + 1 / native_fps, time.monotonic() - 0.5)
                if self._stopping.wait(max(0.0, file_clock - time.monotonic())):
                    return
            grab_started = time.monotonic()
            if capture.grab():
                frames_in_pass += 1
                if source.kind == "webcam":
                    # DirectShow's grab returns at once; only retrieve waits for a new picture.
                    ok, current = capture.retrieve()
                    if not ok:
                        raise SourceError("read_failed")
                if source.is_live and time.monotonic() - grab_started < 0.001:
                    # Buffered frames come quickly, but no source may keep a processor core busy.
                    self._stopping.wait(0.001)
                continue
            if source.is_live:
                raise SourceError("read_failed")
            if not source.loop:
                return
            if frames_in_pass < 2 or not self._rewind(capture):
                raise SourceError("file_unreadable")
            if self._tracking:
                self._tracking.scene_changed()
            frames_in_pass = 1

    @staticmethod
    def _rewind(capture: cv2.VideoCapture) -> bool:
        return capture.set(cv2.CAP_PROP_POS_FRAMES, 0) and capture.grab()

    def _process(self, frame: np.ndarray, captured_at: float) -> None:
        frame = fit_width(frame, self.config.max_width)
        if self._tracking:
            self._tracking.offer(frame, captured_at)
            if self._recorder:
                self._recorder.add(self.config.camera_id, frame, captured_at)
        self.latest = frame
        self._sequence += 1
        for variant in self.watched:
            width, quality = VARIANTS[variant]
            image = fit_width(frame, width)
            self._outbox.send_frame(
                {
                    "type": "frame",
                    "camera_id": self.config.camera_id,
                    "run_id": self.config.run_id,
                    "variant": variant,
                    "sequence": self._sequence,
                    "captured_at": captured_at,
                    "width": image.shape[1],
                    "height": image.shape[0],
                },
                to_jpeg(image, quality),
            )

    def _report(self, status: str, **fields: Any) -> None:
        self._outbox.send(
            {
                "type": "status",
                "camera_id": self.config.camera_id,
                "run_id": self.config.run_id,
                "status": status,
                "error": None,
                **fields,
            }
        )
