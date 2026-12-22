"""The detection models this application knows. Nothing outside this list can be loaded."""

import hashlib
import shutil
import urllib.request
from dataclasses import dataclass
from pathlib import Path

_RELEASE = "https://github.com/ultralytics/assets/releases/download/v8.4.0"
LICENSE = "AGPL-3.0"


@dataclass(frozen=True)
class ModelInfo:
    name: str
    description: str
    sha256: str

    @property
    def filename(self) -> str:
        return f"{self.name}.pt"

    @property
    def url(self) -> str:
        return f"{_RELEASE}/{self.filename}"


MODELS = {
    m.name: m
    for m in (
        ModelInfo(
            "yolo26n",
            "Fastest, misses more small or distant objects",
            "9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef",
        ),
        ModelInfo(
            "yolo26s",
            "Balanced",
            "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b",
        ),
        ModelInfo(
            "yolo26m",
            "Most accurate, needs the most GPU time",
            "401cea9ab23ad19246ff7744859816bc599f350e93c9dd30367b6f0a0745d0b7",
        ),
    )
}
DEFAULT_MODEL = "yolo26s"


def download(model: ModelInfo, folder: Path) -> Path:
    """Fetch a model and keep it only if it is exactly the published file."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / model.filename
    if target.is_file() and _digest(target) == model.sha256:
        return target
    part = target.with_suffix(".part")
    try:
        with urllib.request.urlopen(model.url, timeout=30) as source, part.open("wb") as file:  # noqa: S310
            shutil.copyfileobj(source, file)
        if _digest(part) != model.sha256:
            raise ValueError(f"The downloaded file for {model.name} is not the expected one.")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    return target


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
