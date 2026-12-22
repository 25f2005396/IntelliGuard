"""Runs the vision process, restarts it when it fails and routes its messages.

The process starts with the first camera or connection test, not with the API.
"""

import contextlib
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from typing import Any

from app.core.config import BACKEND_DIR
from app.schemas.camera import CameraStatus, DetectorStatus
from app.vision import protocol

logger = logging.getLogger("intelliguard.supervisor")

HEARTBEAT_TIMEOUT = 15.0
STABLE_AFTER = 60.0
MAX_BACKOFF = 30.0

StatusCallback = Callable[[CameraStatus, bool], None]
FrameCallback = Callable[[dict[str, Any], bytes], None]
TracksCallback = Callable[[dict[str, Any]], None]
DetectorCallback = Callable[[DetectorStatus], None]
EvidenceCallback = Callable[[dict[str, Any]], None]
CloserLookCallback = Callable[[dict[str, Any], bytes], None]


class VisionSupervisor:
    def __init__(
        self,
        on_status: StatusCallback,
        on_frame: FrameCallback,
        command: list[str] | None = None,
        first_backoff: float = 1.0,
        on_tracks: TracksCallback = lambda _: None,
        on_detector: DetectorCallback = lambda _: None,
        on_evidence: EvidenceCallback = lambda _: None,
        on_person: CloserLookCallback = lambda _, __: None,
    ) -> None:
        self._on_person = on_person
        self._on_evidence = on_evidence
        self._on_tracks = on_tracks
        self._on_detector = on_detector
        self._on_status = on_status
        self._on_frame = on_frame
        self._command = command or [sys.executable, "-m", "app.workers.vision_process"]
        self._first_backoff = first_backoff
        # Reentrant, because status callbacks are made while it is held to keep them in order.
        self._lock = threading.RLock()
        self._process: subprocess.Popen[bytes] | None = None
        self._configs: dict[str, dict[str, Any]] = {}
        self._statuses: dict[str, CameraStatus] = {}
        self._variants: dict[str, frozenset[str]] = {}
        self._probes: dict[str, Future[protocol.Message]] = {}
        self._run_id = 0
        self._started_at = self._last_message = 0.0
        self._restart_at: float | None = None
        self._failures = 0
        self._closing = threading.Event()
        self.restarts = 0
        self.detector = DetectorStatus()
        self._detector_config: dict[str, Any] | None = None
        self._buffer_config: dict[str, Any] | None = None
        self._analyst_config: dict[str, Any] | None = None

    # Commands

    def set_detector(self, config: dict[str, Any]) -> None:
        with self._lock:
            if config != self._detector_config:
                self._detector_config = config
                self._send({"op": "detector", "config": config})

    def set_buffer(self, config: dict[str, Any]) -> None:
        """Which cameras keep their last seconds in memory for evidence."""
        with self._lock:
            if config != self._buffer_config:
                self._buffer_config = config
                self._send({"op": "buffer", "config": config})

    def set_analyst(self, config: dict[str, Any]) -> None:
        """Which cameras need body joints, clothing colours or enrolled faces."""
        with self._lock:
            if config != self._analyst_config:
                self._analyst_config = config
                self._send({"op": "analyst", "config": config})

    def capture(self, request: dict[str, Any]) -> None:
        """Ask for a snapshot and a clip. The answers arrive as evidence messages."""
        self._send({"op": "capture", "request": request})

    def start_camera(
        self,
        camera_id: str,
        source: dict[str, Any],
        *,
        max_width: int,
        target_fps: int,
        detection: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self._run_id += 1
            self._configs[camera_id] = {
                "camera_id": camera_id,
                "run_id": self._run_id,
                "source": source,
                "max_width": max_width,
                "target_fps": target_fps,
                "detection": detection,
            }
            self._set_status(CameraStatus(camera_id=camera_id, status="connecting"))
            if self._process:
                self._send_start(camera_id)
            elif self._restart_at is None:
                self._spawn()

    def stop_camera(self, camera_id: str) -> None:
        with self._lock:
            if self._configs.pop(camera_id, None) is None:
                return
            self._send({"op": "stop", "camera_id": camera_id})
            self._set_status(CameraStatus(camera_id=camera_id))
            self._statuses.pop(camera_id, None)

    def set_failed(self, camera_id: str, error: str) -> None:
        """Show a problem that prevented the camera from starting at all."""
        with self._lock:
            self._set_status(CameraStatus(camera_id=camera_id, status="stopped", error=error))

    def watch(self, camera_id: str, variants: Iterable[str]) -> None:
        """Frames are encoded only for the sizes someone is viewing."""
        with self._lock:
            self._variants[camera_id] = frozenset(variants)
            if not self._variants[camera_id]:
                del self._variants[camera_id]
            wanted = sorted(self._variants.get(camera_id, ()))
            self._send({"op": "watch", "camera_id": camera_id, "variants": wanted})

    def probe(self, source: dict[str, Any], timeout: float = 25.0) -> protocol.Message:
        """Open a source once and return its details and a preview image."""
        return self._ask({"op": "probe", "source": source}, b"", timeout)

    def enrol(self, models_dir: str, image: bytes, timeout: float = 25.0) -> dict[str, Any]:
        """Turn the face in a portrait into numbers."""
        return self._ask({"op": "enrol", "models_dir": models_dir}, image, timeout)[0]

    def _ask(self, command: dict[str, Any], payload: bytes, timeout: float) -> protocol.Message:
        request_id = uuid.uuid4().hex
        future: Future[protocol.Message] = Future()
        with self._lock:
            if not self._process and self._restart_at is None:
                self._spawn()
            if not self._process:
                return {"ok": False, "error": "vision_unavailable"}, b""
            self._probes[request_id] = future
            self._send(command | {"request_id": request_id}, payload)
        try:
            return future.result(timeout)
        except TimeoutError:
            return {"ok": False, "error": "timed_out"}, b""
        finally:
            with self._lock:
                self._probes.pop(request_id, None)

    # State

    def status_of(self, camera_id: str) -> CameraStatus:
        with self._lock:
            return self._statuses.get(camera_id) or CameraStatus(camera_id=camera_id)

    def statuses(self) -> list[CameraStatus]:
        with self._lock:
            return list(self._statuses.values())

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._configs)

    @property
    def state(self) -> str:
        with self._lock:
            if self._process:
                return "running"
            return "restarting" if self._restart_at is not None else "idle"

    @property
    def pid(self) -> int | None:
        with self._lock:
            return self._process.pid if self._process else None

    def close(self) -> None:
        self._closing.set()
        with self._lock:
            process, self._process = self._process, None
        if process is None:
            return
        with contextlib.suppress(OSError):
            process.stdin.close()  # Tells the process to release its cameras and end.
        try:
            process.wait(8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    # Internals

    def _spawn(self) -> None:
        """The caller holds the lock."""
        # The process needs none of the application's secrets, so it is not given them.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("IG_")}
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        process = subprocess.Popen(  # noqa: S603
            self._command,
            cwd=BACKEND_DIR,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=flags,
        )
        self._process = process
        self._restart_at = None
        self._started_at = self._last_message = time.monotonic()
        threading.Thread(target=self._read, args=(process,), daemon=True).start()
        threading.Thread(target=self._watch_over, args=(process,), daemon=True).start()
        if self._detector_config:
            self._send({"op": "detector", "config": self._detector_config})
        if self._buffer_config:
            self._send({"op": "buffer", "config": self._buffer_config})
        if self._analyst_config:
            self._send({"op": "analyst", "config": self._analyst_config})
        for camera_id in self._configs:
            self._send_start(camera_id)

    def _send_start(self, camera_id: str) -> None:
        self._send(
            {
                "op": "start",
                "config": self._configs[camera_id],
                "variants": sorted(self._variants.get(camera_id, ())),
            }
        )

    def _send(self, command: dict[str, Any], payload: bytes = b"") -> None:
        with self._lock:
            if not self._process:
                return
            try:
                self._process.stdin.write(protocol.encode(command, payload))
                self._process.stdin.flush()
            except OSError:
                pass  # The reader notices that the process ended and restarts it.

    def _read(self, process: subprocess.Popen[bytes]) -> None:
        try:
            while (message := protocol.read(process.stdout)) is not None:
                self._last_message = time.monotonic()
                self._receive(*message)
        except Exception:
            logger.exception("reading from the vision process failed")
        process.kill()
        process.wait()
        self._handle_exit(process)

    def _receive(self, header: dict[str, Any], payload: bytes) -> None:
        kind = header.pop("type")
        if kind == "probe":
            with self._lock:
                future = self._probes.pop(header["request_id"], None)
            if future:
                future.set_result((header, payload))
        elif kind == "detector":
            self._set_detector_status(DetectorStatus(**header))
        elif kind == "evidence":
            self._on_evidence(header)
        elif kind in ("appearance", "face"):
            self._on_person({"kind": kind, **header}, payload)
        elif kind in ("frame", "status", "tracks"):
            with self._lock:
                config = self._configs.get(header["camera_id"])
                if config is None or config["run_id"] != header.pop("run_id"):
                    return  # From before the camera was stopped or changed.
                if kind == "status":
                    self._set_status(CameraStatus(**header))
                    return
                if kind == "tracks":
                    # Under the lock, so tracks cannot arrive after the camera has stopped.
                    self._on_tracks(header)
                    return
            self._on_frame(header, payload)

    def _set_status(self, status: CameraStatus) -> None:
        previous = self._statuses.get(status.camera_id)
        changed = previous is None or (previous.status, previous.error) != (
            status.status,
            status.error,
        )
        self._statuses[status.camera_id] = status
        self._on_status(status, changed)

    def _set_detector_status(self, status: DetectorStatus) -> None:
        self.detector = status
        self._on_detector(status)

    def _handle_exit(self, process: subprocess.Popen[bytes]) -> None:
        with self._lock:
            for future in self._probes.values():
                future.set_result(({"ok": False, "error": "vision_unavailable"}, b""))
            self._probes.clear()
            if self._closing.is_set() or self._process is not process:
                return
            self._process = None
            if time.monotonic() - self._started_at > STABLE_AFTER:
                self._failures = 0
            delay = min(self._first_backoff * 2**self._failures, MAX_BACKOFF)
            self._failures += 1
            self.restarts += 1
            self._restart_at = time.monotonic() + delay
            logger.error("vision process ended with code %s", process.returncode)
            self._set_detector_status(DetectorStatus())
            for camera_id in self._configs:
                self._set_status(
                    CameraStatus(
                        camera_id=camera_id, status="reconnecting", error="vision_unavailable"
                    )
                )
        if not self._closing.wait(delay):
            with self._lock:
                if self._process is None and not self._closing.is_set():
                    self._spawn()

    def _watch_over(self, process: subprocess.Popen[bytes]) -> None:
        """End a process that is running but no longer responding."""
        while process.poll() is None and not self._closing.wait(1):
            if time.monotonic() - self._last_message > HEARTBEAT_TIMEOUT:
                logger.error("vision process stopped responding")
                process.kill()
                return
