"""Captures one camera on its own thread, reconnecting when it fails."""

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np

from app.vision.sources import Source, SourceError, fit_width, open_source, to_jpeg

logger = logging.getLogger("intelliguard.vision")

METRICS_INTERVAL = 2.0
MAX_BACKOFF = 30.0
# variant -> (width limit, JPEG quality)
VARIANTS: dict[str, tuple[int, int]] = {"preview": (640, 70), "full": (1920, 82)}


class Outbox(Protocol):
    def send(self, header: dict[str, Any], payload: bytes = b"") -> None: ...
    def send_frame(self, header: dict[str, Any], jpeg: bytes) -> None: ...


@dataclass(frozen=True)
class CameraConfig:
    camera_id: str
    # Changes with every start, so late messages from an earlier run can be ignored.
    run_id: int
    source: Source
    max_width: int
    target_fps: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CameraConfig:
        return cls(**{**data, "source": Source.from_dict(data["source"])})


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


class CameraWorker(threading.Thread):
    def __init__(
        self,
        config: CameraConfig,
        outbox: Outbox,
        predecessor: threading.Thread | None = None,
        first_backoff: float = 1.0,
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
            frames_in_pass = 1

    @staticmethod
    def _rewind(capture: cv2.VideoCapture) -> bool:
        return capture.set(cv2.CAP_PROP_POS_FRAMES, 0) and capture.grab()

    def _process(self, frame: np.ndarray, captured_at: float) -> None:
        """Detection will be added here in Phase 3."""
        frame = fit_width(frame, self.config.max_width)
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
