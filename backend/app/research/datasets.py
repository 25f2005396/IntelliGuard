"""Labelled data in folders: reading, checking and counting it.

detection  images/<split>/*.jpg, labels/<split>/*.txt in YOLO format, classes.txt
tracking   <split>/<sequence>/img1/*.jpg, gt/gt.txt and seqinfo.ini in MOTChallenge format
movement   <split>.jsonl, a line for each track: {"path", "company", "at", "abnormal"}
"""

import configparser
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from app.vision.classes import CLASSES

SPLITS = ("train", "val", "test")
PICTURES = {".jpg", ".jpeg", ".png", ".bmp"}
MAX_PROBLEMS = 50


@dataclass(frozen=True)
class Picture:
    path: Path
    boxes: dict[str, np.ndarray]  # By class, in pixels of the picture.


def format_of(folder: Path) -> str | None:
    if (folder / "classes.txt").is_file() and (folder / "images").is_dir():
        return "detection"
    if any((folder / f"{s}.jsonl").is_file() for s in SPLITS):
        return "movement"
    if any(next((folder / s).glob("*/gt/gt.txt"), None) for s in SPLITS):
        return "tracking"
    return None


def classes_of(folder: Path) -> list[str]:
    lines = (folder / "classes.txt").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip()]


def pictures(folder: Path, split: str) -> list[Path]:
    root = folder / "images" / split
    return (
        sorted(p for p in root.glob("*") if p.suffix.lower() in PICTURES) if root.is_dir() else []
    )


def label_of(folder: Path, picture: Path) -> Path:
    return folder / "labels" / picture.parent.name / f"{picture.stem}.txt"


def read_label(path: Path) -> list[tuple[int, float, float, float, float]]:
    """Class and box as centre and size, in fractions. A picture without a file has no objects."""
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            name, *box = line.split()
            if len(box) != 4:
                raise ValueError("a row needs a class and four numbers")
            x, y, w, h = (float(v) for v in box)
            rows.append((int(name), x, y, w, h))
    return rows


def sequences(folder: Path, split: str) -> list[Path]:
    root = folder / split
    return sorted(p for p in root.glob("*") if (p / "gt" / "gt.txt").is_file())


@dataclass(frozen=True)
class SequenceInfo:
    frame_rate: float
    length: int
    pictures: Path
    suffix: str

    def picture(self, number: int) -> Path:
        return self.pictures / f"{number:06d}{self.suffix}"


def sequence_info(sequence: Path) -> SequenceInfo:
    parser = configparser.ConfigParser()
    parser.read(sequence / "seqinfo.ini", encoding="utf-8")
    info = parser["Sequence"]
    return SequenceInfo(
        float(info["frameRate"]),
        int(info["seqLength"]),
        sequence / Path(info.get("imDir", "img1")).name,
        info.get("imExt", ".jpg"),
    )


def read_tracks(sequence: Path) -> dict[int, tuple[list[int], np.ndarray]]:
    """True ids and boxes for each picture number. Rows marked with 0 are to be ignored."""
    found: dict[int, tuple[list[int], list[list[float]]]] = defaultdict(lambda: ([], []))
    for line in (sequence / "gt" / "gt.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        frame, number, x, y, w, h, *rest = (float(v) for v in line.split(","))
        if rest and rest[0] == 0:
            continue
        ids, boxes = found[int(frame)]
        ids.append(int(number))
        boxes.append([x, y, x + w, y + h])
    return {frame: (ids, np.array(boxes)) for frame, (ids, boxes) in found.items()}


def movements(folder: Path, split: str) -> Iterator[dict[str, Any]]:
    path = folder / f"{split}.jsonl"
    if path.is_file():
        with path.open(encoding="utf-8") as file:
            for line in file:
                if line.strip():
                    yield json.loads(line)


# Checking


def _files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file())


def checksum(
    folder: Path, progress: Callable[[float], None] = lambda _: None
) -> tuple[str, dict[Path, str]]:
    """One number for the names and contents of all files, and one for each file."""
    total, each = hashlib.sha256(), {}
    files = _files(folder)
    for i, path in enumerate(files):
        with path.open("rb") as file:
            each[path] = hashlib.file_digest(file, "sha256").hexdigest()
        total.update(f"{path.relative_to(folder).as_posix()}\0{each[path]}\n".encode())
        if i % 50 == 0:
            progress(i / len(files))
    return total.hexdigest(), each


class _Problems:
    def __init__(self) -> None:
        self.found: list[dict[str, str]] = []
        self.count: Counter[str] = Counter()

    def add(self, level: str, text: str) -> None:
        self.count[level] += 1
        if len(self.found) < MAX_PROBLEMS:
            self.found.append({"level": level, "text": text})


def inspect(folder: Path, progress: Callable[[float], None] = lambda _: None) -> dict[str, Any]:
    """Checks a dataset and counts what is in it. Errors make it unusable, warnings do not."""
    kind = format_of(folder)
    if kind is None:
        return {
            "kind": None,
            "checksum": "",
            "statistics": {},
            "errors": 1,
            "warnings": 0,
            "problems": [{"level": "error", "text": "The folder has none of the known formats."}],
        }
    problems = _Problems()
    total, digests = checksum(folder, progress)
    check = {"detection": _detection, "tracking": _tracking, "movement": _movement}[kind]
    statistics = check(folder, digests, problems)
    if not statistics["splits"].get("test", {}).get("items"):
        problems.add("error", "There is no test data. Results need data kept only for testing.")
    return {
        "kind": kind,
        "checksum": total,
        "statistics": statistics,
        "errors": problems.count["error"],
        "warnings": problems.count["warning"],
        "problems": problems.found,
    }


def _mixed(by_digest: dict[str, set[str]], problems: _Problems, what: str) -> None:
    mixed = sum(len(s) > 1 for s in by_digest.values())
    if mixed:
        problems.add("error", f"{mixed} {what} are in more than one split. Tests would be unfair.")


def _detection(folder: Path, digests: dict[Path, str], problems: _Problems) -> dict[str, Any]:
    names = classes_of(folder)
    unknown = [n for n in names if n not in CLASSES]
    if unknown:
        listed = ", ".join(unknown[:10])
        problems.add("warning", f"These classes are not detected here and are left out: {listed}.")
    if len(unknown) == len(names):
        problems.add("error", "None of the classes is one that the detector knows.")
    where: dict[str, set[str]] = defaultdict(set)
    splits, areas = {}, []
    for split in SPLITS:
        counts: Counter[str] = Counter()
        images = pictures(folder, split)
        without = 0
        for picture in images:
            where[digests[picture]].add(split)
            label = label_of(folder, picture)
            try:
                rows = read_label(label)
            except (ValueError, UnicodeDecodeError) as error:
                problems.add("error", f"{label.relative_to(folder).as_posix()}: {error}.")
                continue
            without += not rows
            for name, x, y, w, h in rows:
                if not 0 <= name < len(names):
                    problems.add("error", f"{label.name}: there is no class number {name}.")
                    continue
                inside = min(x - w / 2, y - h / 2) > -0.01 and max(x + w / 2, y + h / 2) < 1.01
                if not (w > 0 and h > 0 and inside):
                    problems.add("error", f"{label.name}: a box is empty or outside the picture.")
                counts[names[name]] += 1
                areas.append(w * h)
        known = {p.stem for p in images}
        labels = folder / "labels" / split
        lost = [p for p in labels.glob("*.txt") if p.stem not in known] if labels.is_dir() else []
        if lost:
            problems.add("warning", f"{len(lost)} label files in {split} have no picture.")
        splits[split] = {
            "items": len(images),
            "annotations": sum(counts.values()),
            "classes": dict(counts),
            "without_objects": without,
        }
    _mixed(where, problems, "pictures")
    return {
        "unit": "pictures",
        "splits": splits,
        "median_box_share": float(np.median(areas)) if areas else None,
    }


def _tracking(folder: Path, digests: dict[Path, str], problems: _Problems) -> dict[str, Any]:
    where: dict[str, set[str]] = defaultdict(set)
    splits = {}
    for split in SPLITS:
        rows = []
        for sequence in sequences(folder, split):
            try:
                info, truth = sequence_info(sequence), read_tracks(sequence)
            except (KeyError, ValueError, configparser.Error) as error:
                problems.add("error", f"{split}/{sequence.name} could not be read: {error}.")
                continue
            files = [p for p in digests if p.parent == info.pictures]
            for path in files:
                where[digests[path]].add(split)
            if len(files) < info.length:
                text = f"{sequence.name}: {len(files)} of {info.length} pictures are there."
                problems.add("error", text)
            if truth and max(truth) > info.length:
                problems.add("error", f"{sequence.name}: labels go on after the last picture.")
            boxes = np.concatenate([b for _, b in truth.values()]) if truth else np.zeros((0, 4))
            if len(boxes) and (boxes[:, 2:] <= boxes[:, :2]).any():
                problems.add("error", f"{sequence.name}: a box is empty.")
            if any(len(set(ids)) < len(ids) for ids, _ in truth.values()):
                problems.add("error", f"{sequence.name}: an id appears twice in one picture.")
            rows.append(
                {
                    "name": sequence.name,
                    "pictures": info.length,
                    "frame_rate": info.frame_rate,
                    "objects": len({i for ids, _ in truth.values() for i in ids}),
                    "annotations": len(boxes),
                }
            )
        splits[split] = {
            "items": sum(r["pictures"] for r in rows),
            "annotations": sum(r["annotations"] for r in rows),
            "classes": {"person": sum(r["annotations"] for r in rows)} if rows else {},
            "sequences": rows,
        }
    _mixed(where, problems, "pictures")
    return {"unit": "pictures", "splits": splits}


def _movement(folder: Path, _: dict[Path, str], problems: _Problems) -> dict[str, Any]:
    where: dict[str, set[str]] = defaultdict(set)
    splits = {}
    for split in SPLITS:
        counts: Counter[str] = Counter()
        number = 0
        try:
            for number, row in enumerate(movements(folder, split), 1):  # noqa: B007
                path = np.array(row["path"], float)
                datetime.fromisoformat(row["at"])
                if path.ndim != 2 or path.shape[1] != 3 or (np.diff(path[:, 0]) < 0).any():
                    raise ValueError("a path needs [seconds, x, y] in order")
                where[hashlib.sha256(path.tobytes()).hexdigest()].add(split)
                counts["unusual" if row["abnormal"] else "normal"] += 1
                int(row["company"])
        except (KeyError, ValueError, TypeError) as error:
            problems.add("error", f"{split}.jsonl, line {max(number, 1)}: {error}.")
        splits[split] = {
            "items": sum(counts.values()),
            "annotations": sum(counts.values()),
            "classes": dict(counts),
        }
    if splits["train"]["classes"].get("unusual"):
        problems.add("error", "The training data must hold only normal movement.")
    if splits["train"]["items"] < 100:
        problems.add("error", "At least 100 normal movements are needed for training.")
    _mixed(where, problems, "movements")
    return {"unit": "movements", "splits": splits}
