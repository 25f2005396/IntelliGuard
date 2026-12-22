"""Turns downloaded public datasets into the formats used here, with fixed splits."""

import hashlib
import io
import json
import re
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image

# Whole videos, so the same people never appear in both splits.
MOT_VAL = frozenset({"TUD-Campus", "ETH-Sunnyday", "KITTI-13", "ADL-Rundle-8"})


def _start(folder: Path) -> None:
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"{folder} is not empty.")
    folder.mkdir(parents=True, exist_ok=True)


def _split_of(name: str, val_share: float) -> str:
    """The same name always goes to the same split."""
    return "val" if hashlib.sha256(name.encode()).digest()[0] < 256 * val_share else "test"


def penn_fudan(archive: Path, folder: Path) -> int:
    """170 street photos. Models here are not trained on them, so there is no training split."""
    _start(folder)
    count = 0
    with zipfile.ZipFile(archive) as source:
        for name in sorted(source.namelist()):
            if not re.fullmatch(r"PennFudanPed/PNGImages/[\w-]+\.png", name):
                continue
            stem = Path(name).stem
            text = source.read(f"PennFudanPed/Annotation/{stem}.txt").decode("latin-1")
            data = source.read(name)
            with Image.open(io.BytesIO(data)) as picture:
                width, height = picture.size
            split = _split_of(stem, 0.3)
            rows = []
            for x1, y1, x2, y2 in re.findall(
                r"\(Xmax, Ymax\) : \((\d+), (\d+)\) - \((\d+), (\d+)\)", text
            ):
                left, top, right, bottom = int(x1) - 1, int(y1) - 1, int(x2), int(y2)
                box = (
                    (left + right) / 2 / width,
                    (top + bottom) / 2 / height,
                    (right - left) / width,
                    (bottom - top) / height,
                )
                rows.append("0 " + " ".join(f"{v:.6f}" for v in box))
            for kind, suffix, content in (
                ("images", "png", data),
                ("labels", "txt", ("\n".join(rows) + "\n").encode()),
            ):
                target = folder / kind / split / f"{stem}.{suffix}"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
            count += 1
    (folder / "classes.txt").write_text("person\n", encoding="utf-8")
    return count


def mot15(archive: Path, folder: Path) -> int:
    """The labelled videos of MOT15. The official test videos come without labels."""
    _start(folder)
    names = set()
    with zipfile.ZipFile(archive) as source:
        for name in source.namelist():
            match = re.fullmatch(
                r"MOT15/train/([\w-]+)/(img1/\d+\.jpg|gt/gt\.txt|seqinfo\.ini)", name
            )
            if match:
                split = "val" if match[1] in MOT_VAL else "test"
                target = folder / split / match[1] / match[2]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read(name))
                names.add(match[1])
    return len(names)


def simulated_movement(folder: Path, seed: int = 7) -> int:
    """People on three ways through a hall, and five kinds of unusual movement. Not real people."""
    _start(folder)
    random = np.random.default_rng(seed)
    unusual = ("fast", "lingers", "pacing", "wrong_way", "night")
    plan = {
        "train": ["normal"] * 1000,
        "val": ["normal"] * 500 + [k for k in unusual for _ in range(50)],
        "test": ["normal"] * 2000 + [k for k in unusual for _ in range(100)],
    }
    for split, kinds in plan.items():
        with (folder / f"{split}.jsonl").open("w", encoding="utf-8", newline="\n") as file:
            for kind in kinds:
                file.write(json.dumps(_movement(random, kind)) + "\n")
    return sum(map(len, plan.values()))


def _movement(random: np.random.Generator, kind: str) -> dict[str, object]:
    ways = (((0.02, 0.62), (0.95, 0.7)), ((0.95, 0.8), (0.03, 0.75)), ((0.5, 0.45), (0.45, 0.97)))
    start, end = ways[random.integers(3)] if kind != "wrong_way" else ((0.05, 0.97), (0.9, 0.42))
    first, last = (np.array(p) + random.normal(0, 0.03, 2) for p in (start, end))
    speed = max(random.normal(0.1, 0.02) * (3.2 if kind == "fast" else 1), 0.04)
    length = float(np.linalg.norm(last - first)) / speed
    times = np.arange(0, length, 0.2)
    points = first + (last - first) * (times / length)[:, None]
    if kind == "lingers":
        times = np.arange(0, random.uniform(20, 60), 0.2)
        drift = np.cumsum(random.normal(0, 0.003, (len(times), 2)), axis=0)
        points = first + (last - first) * 0.5 + drift
    elif kind == "pacing":
        times = np.arange(0, 40, 0.2)
        points = np.column_stack([0.4 + 0.2 * np.sin(times / 2), np.full(len(times), 0.7)])
    points = np.clip(points + random.normal(0, 0.002, points.shape), 0, 1)
    hour = 3.0 if kind == "night" else float(np.clip(random.normal(13, 2.5), 7, 20))
    at = datetime(2026, 5, 4, tzinfo=UTC) + timedelta(hours=hour)
    path = [
        [round(float(t), 1), round(float(x), 4), round(float(y), 4)]
        for t, (x, y) in zip(times, points, strict=True)
    ]
    return {
        "path": path,
        "company": int(random.poisson(1)),
        "at": at.isoformat(timespec="seconds"),
        "abnormal": kind != "normal",
        "kind": kind,
    }
