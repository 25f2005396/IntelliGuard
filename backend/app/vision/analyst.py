"""Looks closer at tracked people, on its own thread, for cameras where that is switched on.

Clothing colours are for suggesting movements between cameras. Faces are for recognising enrolled
people. When there is too much to do, pictures are skipped: detection never waits for this.
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.vision import appearance
from app.vision.faces import FaceError, FaceReader
from app.vision.sources import to_jpeg
from app.vision.tracker import Track, iou

logger = logging.getLogger("intelliguard.analyst")
WAITING = 32
APPEARANCE_INTERVAL = 1.0
FACE_INTERVAL = 0.7
# Attempts per track, so nobody is examined for as long as they stay.
FACE_ATTEMPTS = 12
MIN_HEIGHT = 60
PICTURE_HEIGHT = 200


@dataclass
class _Work:
    kind: str
    key: tuple[str, str, int]
    picture: np.ndarray
    at: float


class Analyst:
    def __init__(self, send: Callable[[dict[str, Any], bytes], None]) -> None:
        self._send = send
        self._appearance: frozenset[str] = frozenset()
        self._faces: frozenset[str] = frozenset()
        self._pose: frozenset[str] = frozenset()
        self._folder: Path | None = None
        self._reader: FaceReader | None = None
        self._reader_lock = threading.Lock()
        self._work: deque[_Work] = deque()
        self._ready = threading.Condition()
        self._thread: threading.Thread | None = None
        # When each track was last examined, and how often its face was.
        self._seen: dict[tuple[str, str, int], dict[str, Any]] = {}

    def configure(self, config: dict[str, Any]) -> None:
        self._appearance = frozenset(config["appearance"])
        self._faces = frozenset(config["faces"])
        self._pose = frozenset(config["pose"])
        self._folder = Path(config["models_dir"])

    def wants_pose(self, camera_id: str) -> bool:
        return camera_id in self._pose

    def offer(
        self, camera_id: str, session_id: str, frame: np.ndarray, tracks: list[Track], at: float
    ) -> None:
        """Called on the detector thread, so it only cuts out what is needed."""
        colours, faces = camera_id in self._appearance, camera_id in self._faces
        if not colours and not faces:
            return
        height, width = frame.shape[:2]
        people = [t for t in tracks if t.class_name == "person" and not t.lost]
        boxes = np.stack([t.box for t in people]) if people else np.empty((0, 4))
        crowded = (iou(boxes, boxes) > 0.1).sum(axis=1) > 1 if people else []
        for track, box, hidden in zip(people, boxes, crowded, strict=True):
            x1, y1 = (max(int(v), 0) for v in box[:2])
            x2, y2 = min(int(box[2]), width), min(int(box[3]), height)
            if y2 - y1 < MIN_HEIGHT or x2 - x1 < MIN_HEIGHT / 4:
                continue
            key = (camera_id, session_id, track.number)
            seen = self._seen.setdefault(key, {"colours": 0.0, "faces": 0.0, "attempts": 0})
            seen["at"] = at
            # Someone partly outside or behind someone else would mix in other colours.
            whole = y2 < height - 2 and x1 > 1 and x2 < width - 2 and not hidden
            if colours and whole and at - seen["colours"] >= APPEARANCE_INTERVAL:
                seen["colours"] = at
                self._add(_Work("appearance", key, frame[y1:y2, x1:x2].copy(), at))
            due = at - seen["faces"] >= FACE_INTERVAL and seen["attempts"] < FACE_ATTEMPTS
            if faces and due:
                seen["faces"] = at
                seen["attempts"] += 1
                top = frame[y1 : y1 + max((y2 - y1) // 2, 1), x1:x2]
                self._add(_Work("face", key, top.copy(), at))
        if len(self._seen) > 500:
            self._seen = {k: v for k, v in self._seen.items() if at - v["at"] < 60}

    def _add(self, work: _Work) -> None:
        with self._ready:
            if len(self._work) >= WAITING:
                return
            self._work.append(work)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="analyst", daemon=True)
                self._thread.start()
            self._ready.notify()

    def _run(self) -> None:
        while True:
            with self._ready:
                self._ready.wait_for(lambda: self._work)
                work = self._work.popleft()
            try:
                self._examine(work)
            except FaceError as error:
                logger.error("faces cannot be read: %s", error.code)
                time.sleep(1)
            except Exception:
                logger.exception("a person could not be examined")

    def _examine(self, work: _Work) -> None:
        camera_id, session_id, number = work.key
        header = {
            "type": work.kind,
            "camera_id": camera_id,
            "session_id": session_id,
            "number": number,
            "at": work.at,
        }
        if work.kind == "appearance":
            numbers = appearance.describe(work.picture)
            scale = min(1.0, PICTURE_HEIGHT / work.picture.shape[0])
            small = cv2.resize(work.picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            size = work.picture.shape[0] * work.picture.shape[1]
            numbers_out = [round(float(v), 5) for v in numbers]
            self._send(header | {"colours": numbers_out, "size": size}, to_jpeg(small, 80))
            return
        reader = self._open()
        if faces := reader.find(work.picture):
            numbers = reader.describe(work.picture, faces[0])
            self._send(header | {"face": [round(float(v), 6) for v in numbers]}, b"")

    def _open(self) -> FaceReader:
        with self._reader_lock:
            if self._reader is None:
                if self._folder is None:
                    raise FaceError("model_missing")
                self._reader = FaceReader(self._folder)
            return self._reader

    def enrol(self, folder: str, image: bytes) -> dict[str, Any]:
        """Read the face in an uploaded portrait. The portrait itself is not kept."""
        picture = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)
        if picture is None:
            return {"ok": False, "error": "not_a_picture"}
        try:
            # A reader of its own, because one reader cannot serve two threads.
            numbers = FaceReader(Path(folder)).enrol(picture)
        except FaceError as error:
            return {"ok": False, "error": error.code}
        return {"ok": True, "face": [float(v) for v in numbers]}
