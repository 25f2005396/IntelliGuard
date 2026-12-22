"""Keeps the last seconds of each camera in memory and cuts evidence out of them.

Pictures are held as JPEG, only for cameras that have rules, and never touch the disk unless an
event asks for them.
"""

import hashlib
import logging
import os
import queue
import shutil
import threading
import time
from bisect import bisect_right
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import cv2
import numpy as np

from app.vision.sources import fit_width, to_jpeg

logger = logging.getLogger("intelliguard.recorder")
WIDTH = 960
QUALITY = 80
MAX_FPS = 10
# Clips that wait share their pictures with the buffer, so they need little extra memory.
WAITING_CLIPS = 40
ENCODER_THREADS = 2
FREE_SPACE_RESERVE = 1024**3
# A picture takes a moment from being captured to arriving here.
SETTLE_SECONDS = 0.5
SNAPSHOT_TYPE = "image/jpeg"


class Encoder(NamedTuple):
    backend: int
    codec: str
    suffix: str
    media_type: str
    options: tuple[int, ...] = ()


# The first one that works is used. Every current browser plays both. H.264 comes with Windows and
# takes about 1.5 s for a clip of 10 s. VP8 works everywhere, but takes 10 to 25 s.
ENCODERS = (
    Encoder(cv2.CAP_MSMF, "H264", ".mp4", "video/mp4"),
    Encoder(
        cv2.CAP_FFMPEG,
        "VP80",
        ".webm",
        "video/webm",
        (cv2.VIDEOWRITER_PROP_BITRATE, 2_500_000),
    ),
)

Picture = tuple[float, bytes]


class Recorder:
    def __init__(self, report: Callable[[dict[str, Any]], None]) -> None:
        self._report = report
        self._seconds = 0.0
        self._wanted: set[str] = set()
        self._pictures: dict[str, deque[Picture]] = {}
        self._due: dict[str, float] = {}
        self._changed = threading.Condition()
        self._requests: list[dict[str, Any]] = []
        self._clips: queue.Queue[tuple[dict[str, Any], list[Picture]]] = queue.Queue(WAITING_CLIPS)
        self._started = False

    def configure(self, config: dict[str, Any]) -> None:
        with self._changed:
            self._seconds = config["seconds"]
            self._wanted = set(config["cameras"])
            for camera_id in self._wanted:
                self._pictures.setdefault(camera_id, deque())
            self._forget()

    def _forget(self) -> None:
        """Drop cameras without rules, but only after the clips of earlier events are complete."""
        needed = self._wanted | {r["camera_id"] for r in self._requests}
        self._pictures = {c: p for c, p in self._pictures.items() if c in needed}

    def add(self, camera_id: str, frame: np.ndarray, captured_at: float) -> None:
        """Called on the camera's own thread."""
        if camera_id not in self._pictures or captured_at < self._due.get(camera_id, 0) - 0.005:
            return
        self._due[camera_id] = max(self._due.get(camera_id, 0) + 1 / MAX_FPS, captured_at)
        jpeg = to_jpeg(fit_width(frame, WIDTH), QUALITY)
        with self._changed:
            pictures = self._pictures.get(camera_id)
            if pictures is None:
                return
            pictures.append((captured_at, jpeg))
            while pictures[0][0] < captured_at - self._seconds:
                pictures.popleft()

    def capture(self, request: dict[str, Any]) -> None:
        with self._changed:
            if not self._started:
                self._started = True
                for run in (self._collect, *[self._encode] * ENCODER_THREADS):
                    threading.Thread(target=run, name=run.__name__, daemon=True).start()
            self._requests.append(request)
            self._changed.notify()

    def _collect(self) -> None:
        """Takes pictures out of the buffer when they are due, before they expire."""
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._requests)
                requests = list(self._requests)
            for request in requests:
                if not request.get("snapshot_done"):
                    request["snapshot_done"] = True
                    self._run(request, "snapshot", self._take_snapshot)
                if time.time() < request["at"] + request["after"] + SETTLE_SECONDS:
                    continue
                since, until = request["at"] - request["before"], request["at"] + request["after"]
                pictures = [p for p in self._copy(request) if since <= p[0] <= until]
                try:
                    self._clips.put_nowait((request, pictures))
                except queue.Full:
                    self._fail(request, "clip", "busy")
                with self._changed:
                    self._requests.remove(request)
                    self._forget()
            time.sleep(0.05)

    def _encode(self) -> None:
        while True:
            request, pictures = self._clips.get()
            self._run(request, "clip", lambda r, p=pictures: write_clip(p, Path(r["path"])))

    def _copy(self, request: dict[str, Any]) -> list[Picture]:
        with self._changed:
            return list(self._pictures.get(request["camera_id"], ()))

    def _take_snapshot(self, request: dict[str, Any]) -> dict[str, Any]:
        pictures = self._copy(request)
        if not pictures:
            raise ValueError("no_pictures")
        captured_at, jpeg = min(pictures, key=lambda p: abs(p[0] - request["at"]))
        height, width = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape[:2]
        path = Path(request["path"] + ".jpg")
        path.write_bytes(jpeg)
        return describe(path, SNAPSHOT_TYPE, width, height, captured_at, captured_at)

    def _run(
        self,
        request: dict[str, Any],
        kind: str,
        make: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        try:
            folder = Path(request["path"]).parent
            folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(folder).free < FREE_SPACE_RESERVE:
                raise ValueError("storage_full")
            facts = make(request)
        except ValueError as error:
            self._fail(request, kind, str(error))
        except Exception:
            logger.exception("evidence could not be written")
            self._fail(request, kind, "write_failed")
        else:
            self._report(
                {"type": "evidence", "event_id": request["event_id"], "kind": kind, "file": facts}
            )

    def _fail(self, request: dict[str, Any], kind: str, error: str) -> None:
        self._report(
            {"type": "evidence", "event_id": request["event_id"], "kind": kind, "error": error}
        )


def write_clip(
    pictures: list[Picture], base: Path, encoders: tuple[Encoder, ...] = ENCODERS
) -> dict[str, Any]:
    """Turn pictures into a video file.

    Pictures arrive unevenly but the file has a fixed rate, so each moment shows the picture that
    was current then. One second of video is therefore one second of real time.
    """
    if len(pictures) < 2:
        raise ValueError("no_pictures")
    times = [p[0] for p in pictures]
    duration = times[-1] - times[0]
    fps = min(max(round((len(times) - 1) / max(duration, 0.1)), 1), MAX_FPS)
    decoded = -1
    frame = cv2.imdecode(np.frombuffer(pictures[0][1], np.uint8), cv2.IMREAD_COLOR)
    height, width = (side // 2 * 2 for side in frame.shape[:2])  # Codecs need even numbers.
    frame = fit_exactly(frame, width, height)
    for encoder in encoders:
        part = Path(f"{base}.part{encoder.suffix}")
        code = cv2.VideoWriter.fourcc(*encoder.codec)
        writer = cv2.VideoWriter(
            str(part), encoder.backend, code, fps, (width, height), encoder.options
        )
        if writer.isOpened():
            break
        part.unlink(missing_ok=True)
    else:
        raise ValueError("encoder_missing")
    try:
        for step in range(int(duration * fps) + 1):
            index = max(bisect_right(times, times[0] + step / fps + 0.001) - 1, 0)
            if index != decoded:
                decoded = index
                data = np.frombuffer(pictures[index][1], np.uint8)
                frame = fit_exactly(cv2.imdecode(data, cv2.IMREAD_COLOR), width, height)
            writer.write(frame)
    finally:
        writer.release()
    path = Path(f"{base}{encoder.suffix}")
    os.replace(part, path)
    return describe(path, encoder.media_type, width, height, times[0], times[-1])


def fit_exactly(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    """The picture size may change when a camera is edited while a clip is being recorded."""
    return frame if frame.shape[:2] == (height, width) else cv2.resize(frame, (width, height))


def describe(
    path: Path, media_type: str, width: int, height: int, starts_at: float, ends_at: float
) -> dict[str, Any]:
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    return {
        "name": path.name,
        "media_type": media_type,
        "size_bytes": path.stat().st_size,
        "sha256": digest,
        "width": width,
        "height": height,
        "starts_at": starts_at,
        "ends_at": ends_at,
    }
