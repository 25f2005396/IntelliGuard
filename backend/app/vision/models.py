"""The model files this application knows. Nothing outside these lists can be loaded."""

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
    suffix: str = ".pt"
    source: str = _RELEASE
    license: str = LICENSE

    @property
    def filename(self) -> str:
        return f"{self.name}{self.suffix}"

    @property
    def url(self) -> str:
        return f"{self.source}/{self.filename}"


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

POSE_MODELS = {
    m.name: m
    for m in (
        ModelInfo(
            "yolo26n-pose",
            "Fastest, less exact joints",
            "eb3bb8268828aeaf515cec23a4bfafd793944a86fe9af94ba7823609c14522a9",
        ),
        ModelInfo(
            "yolo26s-pose",
            "More exact joints",
            "a083adb42303728ae14c4bd6bd56d80da46f82fb2564dbd6f31dcc92ea321646",
        ),
    )
}
DEFAULT_POSE_MODEL = "yolo26s-pose"

_ZOO = "https://github.com/opencv/opencv_zoo/raw/main/models"
FACE_DETECTOR = ModelInfo(
    "face_detection_yunet_2023mar",
    "Finds faces",
    "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ".onnx",
    f"{_ZOO}/face_detection_yunet",
    "MIT",
)
FACE_RECOGNIZER = ModelInfo(
    "face_recognition_sface_2021dec",
    "Turns a face into numbers that can be compared",
    "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ".onnx",
    f"{_ZOO}/face_recognition_sface",
    "Apache-2.0",
)
ALL_MODELS = {
    m.name: m for m in (*MODELS.values(), *POSE_MODELS.values(), FACE_DETECTOR, FACE_RECOGNIZER)
}


def is_genuine(path: Path, sha256: str) -> bool:
    """Model files can run code when loaded, so only the exact published file is accepted."""
    return _digest(path) == sha256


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
