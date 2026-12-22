"""One object detector shared by all cameras, on its own thread.

Each camera offers its newest picture and never waits. The detector takes the waiting pictures of
all cameras as one batch. When it cannot keep up, a newer picture replaces the waiting one, so
results are less frequent but never out of date.
"""

import gc
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from app.vision.classes import CLASSES, NAME_OF_INDEX
from app.vision.models import is_genuine
from app.vision.tracker import LOW_CONFIDENCE, Detection, iou

logger = logging.getLogger("intelliguard.detector")

# A GPU spends about 6 seconds preparing for each new combination of batch size and picture shape.
# So pictures are fitted into a square, batches are filled up to one of these sizes, and all of them
# are prepared while loading. Filling up costs little: 8 pictures take hardly longer than 2.
GPU_BATCHES = (1, 4, 8)
MAX_BATCH = GPU_BATCHES[-1]
IMAGE_SIZE = 640
REPORT_INTERVAL = 2.0
RETRY_AFTER = 30.0
UNLOAD_AFTER = 60.0


class DetectorError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Detector(Protocol):
    device: str

    def detect(self, frames: list[np.ndarray]) -> list[list[Detection]]: ...


class PoseEstimator(Protocol):
    def add_poses(self, frames: list[np.ndarray], found: list[list[Detection]]) -> None: ...


class _Yolo:
    """An Ultralytics model. Nothing outside this file knows about that library."""

    def __init__(
        self, path: Path, sha256: str, device: str, task: str, options: dict[str, Any]
    ) -> None:
        if not path.is_file():
            raise DetectorError("model_missing")
        if not is_genuine(path, sha256):
            raise DetectorError("model_changed")
        # Before the import: no usage reports, no downloads and no installing of packages. Its own
        # settings folder, because the default one is shared with other projects of this user.
        os.environ["YOLO_CONFIG_DIR"] = str(path.parent)
        os.environ["YOLO_OFFLINE"] = "true"
        os.environ["YOLO_AUTOINSTALL"] = "false"
        os.environ["YOLO_VERBOSE"] = "false"
        try:
            import torch
            from PIL import Image

            opener = Image.open
            from ultralytics import YOLO

            # It replaces this for the whole process, to add packages for more kinds of files.
            Image.open = opener
        except ImportError as error:
            raise DetectorError("packages_missing") from error
        use_gpu = device != "cpu" and torch.cuda.is_available()
        if device == "cuda" and not use_gpu:
            raise DetectorError("gpu_unavailable")
        self._torch = torch
        self._options = {
            "imgsz": IMAGE_SIZE,
            **options,
            "device": 0 if use_gpu else "cpu",
            "quantize": 16 if use_gpu else None,
            "verbose": False,
        }
        self.device = torch.cuda.get_device_name(0) if use_gpu else "CPU"
        self._model = YOLO(path, task=task)
        self._batches = GPU_BATCHES if use_gpu else ()
        # With almost no threshold every picture yields boxes, so reading them out is prepared too.
        for size in self._batches or (1,):
            pictures = [np.zeros((IMAGE_SIZE, IMAGE_SIZE, 3), np.uint8)] * size
            self._model.predict(pictures, **self._options | {"conf": 1e-6})

    def _predict(self, frames: list[np.ndarray]) -> list[tuple[Any, float, int, int]]:
        """Results with the scale and margins that lead back to the original picture."""
        fitted = [fit_square(frame, IMAGE_SIZE) for frame in frames]
        pictures = [picture for picture, *_ in fitted]
        size = next((n for n in self._batches if n >= len(frames)), len(frames))
        pictures += [np.zeros_like(pictures[0])] * (size - len(frames))
        try:
            results = self._model.predict(pictures, **self._options)
        except self._torch.cuda.OutOfMemoryError as error:
            raise DetectorError("out_of_memory") from error
        return [(r, *f[1:]) for r, f in zip(results, fitted, strict=False)]

    def close(self) -> None:
        self._model = None
        gc.collect()
        if self._torch.cuda.is_available():
            self._torch.cuda.empty_cache()


class YoloDetector(_Yolo):
    def __init__(
        self, path: Path, sha256: str, device: str = "auto", confidence: float = LOW_CONFIDENCE
    ) -> None:
        classes = [index for index, _ in CLASSES.values()]
        super().__init__(path, sha256, device, "detect", {"conf": confidence, "classes": classes})

    def detect(self, frames: list[np.ndarray]) -> list[list[Detection]]:
        found = []
        for result, scale, left, top in self._predict(frames):
            rows = result.boxes.data.float().cpu().numpy()
            rows[:, :4] = (rows[:, :4] - [left, top, left, top]) / scale
            found.append(
                [Detection(row[:4], float(row[4]), NAME_OF_INDEX[int(row[5])]) for row in rows]
            )
        return found


class YoloPose(_Yolo):
    def __init__(
        self, path: Path, sha256: str, device: str = "auto", confidence: float = 0.25
    ) -> None:
        super().__init__(path, sha256, device, "pose", {"conf": confidence})

    def detect(self, frames: list[np.ndarray]) -> list[list[Detection]]:
        """People with their joints. Used to measure this model on its own."""
        found = []
        for result, scale, left, top in self._predict(frames):
            boxes = result.boxes.xyxy.float().cpu().numpy()
            boxes = (boxes - [left, top, left, top]) / scale
            scores = result.boxes.conf.float().cpu().numpy()
            found.append(
                [Detection(b, float(s), "person") for b, s in zip(boxes, scores, strict=True)]
            )
        return found

    def add_poses(self, frames: list[np.ndarray], found: list[list[Detection]]) -> None:
        """Give each detected person the joints found in the same place."""
        for (result, scale, left, top), detections in zip(
            self._predict(frames), found, strict=True
        ):
            people = [i for i, d in enumerate(detections) if d.class_name == "person"]
            if result.keypoints is None or not len(result.boxes) or not people:
                continue
            boxes = result.boxes.xyxy.float().cpu().numpy()
            boxes = (boxes - [left, top, left, top]) / scale
            joints = result.keypoints.data.float().cpu().numpy()
            joints[:, :, :2] = (joints[:, :, :2] - [left, top]) / scale
            overlap = iou(np.stack([detections[i].box for i in people]), boxes)
            for row, column in zip(*linear_sum_assignment(-overlap), strict=True):
                if overlap[row, column] >= 0.5:
                    index = people[row]
                    detections[index] = replace(detections[index], keypoints=joints[column])


def fit_square(frame: np.ndarray, size: int) -> tuple[np.ndarray, float, int, int]:
    """Scale a picture into a grey square. Returns it with the scale and the left and top margin."""
    height, width = frame.shape[:2]
    scale = size / max(height, width)
    new_width, new_height = round(width * scale), round(height * scale)
    left, top = (size - new_width) // 2, (size - new_height) // 2
    square = np.full((size, size, 3), 114, np.uint8)
    square[top : top + new_height, left : left + new_width] = cv2.resize(
        frame, (new_width, new_height), interpolation=cv2.INTER_LINEAR
    )
    return square, scale, left, top


@dataclass
class _Job:
    frame: np.ndarray
    captured_at: float
    deliver: Callable[[list[Detection], float, tuple[int, int]], None]
    pose: bool = False


def load_yolo(config: dict[str, Any]) -> YoloDetector:
    return YoloDetector(Path(config["path"]), config["sha256"], config["device"])


def load_pose(config: dict[str, Any]) -> YoloPose:
    pose = config["pose"]
    return YoloPose(Path(pose["path"]), pose["sha256"], config["device"])


class DetectionService:
    """Loads the detector when the first camera needs it, and frees it when none does."""

    def __init__(
        self,
        report: Callable[[dict[str, Any]], None],
        load: Callable[[dict[str, Any]], Any] = load_yolo,
        load_pose: Callable[[dict[str, Any]], Any] = load_pose,
    ) -> None:
        self._report_to = report
        self._load = load
        self._load_pose = load_pose
        self._pose: Any = None
        self._pose_loading: object | None = None
        self._pose_failed_at: float | None = None
        self._pose_error: str | None = None
        self._config: dict[str, Any] | None = None
        self._jobs: dict[str, _Job] = {}
        self._ready = threading.Condition()
        self._thread: threading.Thread | None = None
        self._skipped = 0

    def configure(self, config: dict[str, Any]) -> None:
        with self._ready:
            self._config = config
            self._ready.notify()

    def submit(
        self,
        camera_id: str,
        frame: np.ndarray,
        captured_at: float,
        deliver: Callable[[list[Detection], float, tuple[int, int]], None],
        pose: bool = False,
    ) -> None:
        with self._ready:
            if camera_id in self._jobs:
                self._skipped += 1
            # A replaced picture keeps its place in line, so every camera gets its turn.
            self._jobs[camera_id] = _Job(frame, captured_at, deliver, pose)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="detector", daemon=True)
                self._thread.start()
            self._ready.notify()

    def _next_batch(self, timeout: float) -> list[_Job]:
        with self._ready:
            self._ready.wait_for(lambda: self._jobs, timeout)
            keys = list(self._jobs)[:MAX_BATCH]
            return [self._jobs.pop(key) for key in keys]

    def _run(self) -> None:
        detector: Any = None
        loaded: dict[str, Any] | None = None
        failed_at: float | None = None
        last_job = last_report = time.monotonic()
        frames = batches = 0
        busy = 0.0
        while True:
            batch = self._next_batch(5.0)
            now = time.monotonic()
            config = self._config
            if detector and (config != loaded or (not batch and now - last_job > UNLOAD_AFTER)):
                detector.close()
                detector = None
                self._close_pose()
                if config == loaded:
                    self._report("idle")
            if config != loaded:
                failed_at = None
            if not batch or config is None:
                continue
            last_job = now
            if detector is None:
                if failed_at is not None and now - failed_at < RETRY_AFTER:
                    continue
                self._report("loading")
                loaded = config
                try:
                    detector = self._load(config)
                except Exception as error:
                    failed_at = time.monotonic()
                    self._fail(error, "load_failed")
                    continue
                failed_at = None
                self._report("ready", device=detector.device)
                frames = batches = 0
                busy, last_report = 0.0, time.monotonic()
                continue  # The pictures of this batch are out of date by now.
            started = time.perf_counter()
            try:
                results = detector.detect([job.frame for job in batch])
                self._add_poses(batch, results)
            except Exception as error:
                failed_at = time.monotonic()
                self._fail(error, "inference_failed")
                detector.close()
                self._close_pose()
                detector = None
                continue
            busy += time.perf_counter() - started
            frames += len(batch)
            batches += 1
            for job, found in zip(batch, results, strict=True):
                try:
                    job.deliver(found, job.captured_at, job.frame.shape[:2])
                except Exception:
                    logger.exception("a detection result could not be handled")
            now = time.monotonic()
            if now - last_report >= REPORT_INTERVAL:
                elapsed, last_report = now - last_report, now
                with self._ready:
                    skipped, self._skipped = self._skipped, 0
                self._report(
                    "ready",
                    device=detector.device,
                    frames_per_second=round(frames / elapsed, 1),
                    skipped_per_second=round(skipped / elapsed, 1),
                    batch_size=round(frames / batches, 1),
                    inference_ms=round(busy / batches * 1000, 1),
                    busy_percent=round(min(busy / elapsed, 1) * 100),
                )
                frames = batches = 0
                busy = 0.0

    def _add_poses(self, batch: list[_Job], results: list[list[Detection]]) -> None:
        """Without poses, detection goes on. The status says what is wrong with them."""
        wanted = [i for i, job in enumerate(batch) if job.pose]
        config = self._config
        if not wanted or not config or not config.get("pose"):
            return
        now = time.monotonic()
        if self._pose_failed_at is not None and now - self._pose_failed_at < RETRY_AFTER:
            return
        if self._pose is None:
            if self._pose_loading is None:
                # Takes many seconds, during which detection carries on without poses.
                self._pose_loading = object()
                threading.Thread(
                    target=self._prepare_pose, args=(config, self._pose_loading), daemon=True
                ).start()
            return
        try:
            chosen = [results[i] for i in wanted]
            self._pose.add_poses([batch[i].frame for i in wanted], chosen)
        except Exception as error:
            self._close_pose()
            self._pose_failed(error, "inference_failed")

    def _prepare_pose(self, config: dict[str, Any], ticket: object) -> None:
        try:
            pose = self._load_pose(config)
        except Exception as error:
            if self._pose_loading is ticket:
                self._pose_loading = None
                self._pose_failed(error, "load_failed")
            return
        if self._pose_loading is ticket:
            self._pose, self._pose_loading, self._pose_error = pose, None, None
        else:  # Closed or changed in the meantime.
            pose.close()

    def _pose_failed(self, error: Exception, code: str) -> None:
        known = isinstance(error, DetectorError)
        self._pose_error = error.code if known else code  # type: ignore[attr-defined]
        self._pose_failed_at = time.monotonic()
        logger.error("poses failed: %s", self._pose_error, exc_info=None if known else error)

    def _close_pose(self) -> None:
        pose, self._pose, self._pose_loading = self._pose, None, None
        self._pose_failed_at = None
        if pose is not None:
            pose.close()

    def _fail(self, error: Exception, code: str) -> None:
        if isinstance(error, DetectorError):
            code = error.code
            logger.error("detector failed: %s", code)
        else:
            logger.error("detector failed", exc_info=error)
        self._report("failed", error=code)

    def _report(self, state: str, **fields: Any) -> None:
        model = self._config["model"] if self._config else None
        self._report_to(
            {
                "type": "detector",
                "state": state,
                "model": model,
                "pose": self._pose is not None,
                "pose_error": self._pose_error,
                **fields,
            }
        )
