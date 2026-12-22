"""One job in its own process: checking a dataset, or measuring a model on one.

Reads the job as JSON on stdin and writes a line of JSON for progress and one for the result. Has no
database access and no secrets, like the vision process.
"""

import json
import os
import platform
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import psutil

from app.research import datasets, metrics
from app.rules import anomaly
from app.vision.classes import CLASSES
from app.vision.models import MODELS, POSE_MODELS
from app.vision.tracker import ByteTracker, Detection

Progress = Callable[[float], None]
# Low, so average precision sees the whole range.
ALL_CONFIDENCES = 0.001


class JobError(Exception):
    """Shown to people as it is."""


class Resources:
    """Watches what the measurement costs while it runs."""

    def __init__(self) -> None:
        self._process = psutil.Process()
        self._cpu: list[float] = []
        self._gpu: list[float] = []
        self._memory = 0
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def __enter__(self) -> Resources:
        self._process.cpu_percent()
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._done.set()
        self._thread.join(5)

    def _watch(self) -> None:
        read_gpu = _gpu_reader()
        while not self._done.wait(0.5):
            # Of the whole computer, not of one core.
            self._cpu.append(self._process.cpu_percent() / (psutil.cpu_count() or 1))
            self._memory = max(self._memory, self._process.memory_info().rss)
            if read_gpu:
                self._gpu.append(read_gpu())

    def result(self) -> dict[str, float | None]:
        gpu_memory = None
        if "torch" in sys.modules:
            torch = sys.modules["torch"]
            if torch.cuda.is_available() and torch.cuda.max_memory_reserved():
                gpu_memory = round(torch.cuda.max_memory_reserved() / 1024**2)
        return {
            "cpu_percent": round(float(np.mean(self._cpu)), 1) if self._cpu else None,
            "gpu_percent": round(float(np.mean(self._gpu)), 1) if self._gpu else None,
            "memory_mb": round(self._memory / 1024**2) if self._memory else None,
            "gpu_memory_mb": gpu_memory,
        }


def _gpu_reader() -> Callable[[], float] | None:
    try:
        import pynvml

        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        pynvml.nvmlDeviceGetUtilizationRates(handle)
        return lambda: float(pynvml.nvmlDeviceGetUtilizationRates(handle).gpu)
    except Exception:
        return None


def _speed(times: list[float]) -> dict[str, float]:
    values = np.array(times) * 1000
    return {
        "fps": round(1000 / float(values.mean()), 1),
        "latency_ms": round(float(values.mean()), 2),
        "latency_p95_ms": round(float(np.quantile(values, 0.95)), 2),
    }


def _detector(config: dict[str, Any], confidence: float) -> Any:
    from app.vision.detector import DetectorError, YoloDetector, YoloPose

    name = config["model"]
    model = (MODELS | POSE_MODELS)[name]
    kind = YoloDetector if name in MODELS else YoloPose
    try:
        return kind(
            Path(config["models_dir"]) / model.filename,
            model.sha256,
            config["device"],
            confidence,
        )
    except DetectorError as error:
        texts = {
            "model_missing": "The model file is not installed.",
            "model_changed": "The model file is not the published one.",
            "gpu_unavailable": "There is no usable GPU.",
            "packages_missing": "PyTorch and Ultralytics are not installed.",
        }
        raise JobError(texts.get(error.code, "The model could not be loaded.")) from error


def _read(path: Path) -> np.ndarray:
    # Not imread, which cannot open names with letters outside the system's code page.
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise JobError(f"The picture {path.name} cannot be read.")
    return image


def _by_class(found: list[Detection]) -> dict[str, metrics.Boxes]:
    out = {}
    for name in {d.class_name for d in found}:
        own = [d for d in found if d.class_name == name]
        boxes, scores = np.stack([d.box for d in own]), np.array([d.confidence for d in own])
        out[name] = metrics.Boxes(boxes, scores)
    return out


def _run_detection(folder: Path, config: dict[str, Any], progress: Progress) -> dict[str, Any]:
    names = datasets.classes_of(folder)
    images = datasets.pictures(folder, config["split"])
    if config["limit"] and config["limit"] < len(images):
        chosen = np.random.default_rng(config["seed"]).permutation(len(images))[: config["limit"]]
        images = [images[i] for i in sorted(chosen)]
    detector = _detector(config, ALL_CONFIDENCES)
    compared = [n for n in names if n in CLASSES]
    if config["model"] in POSE_MODELS:
        compared = [n for n in compared if n == "person"]
    pairs, times = [], []
    for i, path in enumerate(images):
        frame = _read(path)
        height, width = frame.shape[:2]
        truth: dict[str, list[list[float]]] = {}
        for number, x, y, w, h in datasets.read_label(datasets.label_of(folder, path)):
            box = [(x - w / 2) * width, (y - h / 2) * height]
            box += [(x + w / 2) * width, (y + h / 2) * height]
            truth.setdefault(names[number], []).append(box)
        started = time.perf_counter()
        (found,) = detector.detect([frame])
        times.append(time.perf_counter() - started)
        pairs.append(({k: np.array(v) for k, v in truth.items()}, _by_class(found)))
        progress((i + 1) / len(images))
    totals, rows, curve = metrics.detection(pairs, compared, config["confidence"])
    return {
        "metrics": {"items": len(images), **totals, **_speed(times)},
        "rows": rows,
        "curve": curve,
        "device": detector.device,
    }


def _run_tracking(folder: Path, config: dict[str, Any], progress: Progress) -> dict[str, Any]:
    chosen = datasets.sequences(folder, config["split"])
    step = config["frame_step"]
    plan = []
    for sequence in chosen:
        info = datasets.sequence_info(sequence)
        length = min(info.length, config["limit"] or info.length)
        plan.append((sequence, info, range(1, length + 1, step)))
    total = sum(len(numbers) for *_, numbers in plan)
    detector = _detector(config, min(config["confidence"], 0.1))
    videos, times, done = [], [], 0
    for sequence, info, numbers in plan:
        truth = datasets.read_tracks(sequence)
        tracker = ByteTracker(config["confidence"])
        pictures = []
        for number in numbers:
            frame = _read(info.picture(number))
            started = time.perf_counter()
            (found,) = detector.detect([frame])
            people = [d for d in found if d.class_name == "person"]
            tracks = tracker.update(people, number / info.frame_rate)
            times.append(time.perf_counter() - started)
            visible = [t for t in tracks if not t.lost]
            boxes = np.stack([t.box for t in visible]) if visible else np.zeros((0, 4))
            ids, true_boxes = truth.get(number, ([], np.zeros((0, 4))))
            pictures.append((ids, true_boxes, [t.number for t in visible], boxes))
            done += 1
            progress(done / total)
        videos.append(metrics.Video(sequence.name, pictures))
    totals, rows = metrics.tracking(videos)
    return {
        "metrics": {"items": total, **totals, **_speed(times)},
        "rows": rows,
        "curve": [],
        "device": detector.device,
    }


def _run_movement(folder: Path, config: dict[str, Any], progress: Progress) -> dict[str, Any]:
    """Learns from the training split only, and judges the other one."""

    def read(split: str) -> tuple[np.ndarray, list[dict[str, Any]]]:
        rows = [
            (sample, row)
            for row in datasets.movements(folder, split)
            if (
                sample := anomaly.describe(
                    row["path"], row["company"], datetime.fromisoformat(row["at"])
                )
            )
        ]
        return np.array([s for s, _ in rows]), [r for _, r in rows]

    train, _ = read("train")
    samples, rows = read(config["split"])
    if config["limit"] and config["limit"] < len(rows):
        chosen = np.random.default_rng(config["seed"]).permutation(len(rows))[: config["limit"]]
        samples, rows = samples[chosen], [rows[i] for i in chosen]
    if len(train) < anomaly.MIN_SAMPLES or not len(rows):
        raise JobError("There are too few movements of at least one second.")
    progress(0.3)
    if config["approach"] == "isolation_forest":
        from sklearn.ensemble import IsolationForest

        forest = IsolationForest(n_estimators=200, random_state=config["seed"]).fit(train)
        limit = float(np.quantile(-forest.score_samples(train), 1 - config["allowed_rate"]))

        def score(values: np.ndarray) -> np.ndarray:
            return -forest.score_samples(values)
    else:
        baseline = anomaly.Baseline(train, config["allowed_rate"])
        score, limit = baseline.distances, baseline.limit
    times = []
    for sample in samples[:200]:
        started = time.perf_counter()
        score(sample[None])
        times.append(time.perf_counter() - started)
    scores = score(samples)
    progress(0.9)
    labels = np.array([bool(r["abnormal"]) for r in rows])
    totals, curve = metrics.binary(labels, scores, scores > limit)
    kinds = [r.get("kind") or ("unusual" if r["abnormal"] else "normal") for r in rows]
    by_kind = [
        {
            "name": kind,
            "objects": kinds.count(kind),
            "reported": float((scores > limit)[[k == kind for k in kinds]].mean()),
        }
        for kind in sorted(set(kinds))
    ]
    return {
        "metrics": {"items": len(rows), **totals, **_speed(times)},
        "rows": by_kind,
        "curve": curve,
        "device": "CPU",
    }


def environment(device: str) -> dict[str, str]:
    names = ("numpy", "scipy", "scikit-learn", "opencv-python", "torch", "ultralytics")
    found = {}
    for name in names:
        try:
            found[name] = version(name)
        except ImportError:
            continue
    return {
        "device": device,
        "processor": platform.processor(),
        "system": platform.platform(),
        "python": platform.python_version(),
        **found,
    }


def run(job: dict[str, Any], progress: Progress = lambda _: None) -> dict[str, Any]:
    folder = Path(job["folder"])
    if not folder.is_dir():
        raise JobError("The folder of the dataset is missing.")
    if job["op"] == "inspect":
        return datasets.inspect(folder, progress)
    if datasets.checksum(folder)[0] != job["checksum"]:
        raise JobError("The files changed since this version was checked. Register a new version.")
    config = job["config"]
    measure = {
        "detection": _run_detection,
        "tracking": _run_tracking,
        "movement": _run_movement,
    }[job["kind"]]
    with Resources() as resources:
        result = measure(folder, config, progress)
    result["metrics"] |= resources.result()
    result["environment"] = environment(result.pop("device"))
    return result


def main() -> int:
    # Libraries print to stdout, which would mix with the answers.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    last = 0.0

    def send(message: dict[str, Any]) -> None:
        out.write(json.dumps(message, allow_nan=False) + "\n")
        out.flush()

    def progress(share: float) -> None:
        nonlocal last
        if time.monotonic() - last > 0.5:
            last = time.monotonic()
            send({"progress": round(share, 3)})

    try:
        send({"result": run(json.loads(sys.stdin.readline()), progress)})
    except JobError as error:
        send({"error": str(error)})
    except Exception as error:
        import traceback

        traceback.print_exc()
        send({"error": f"It stopped unexpectedly ({type(error).__name__}). See the server log."})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
