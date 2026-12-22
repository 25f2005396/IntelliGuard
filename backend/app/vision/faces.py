"""Finds a face and turns it into numbers that can be compared. Optional, and off by default."""

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.vision.models import FACE_DETECTOR, FACE_RECOGNIZER, is_genuine

# Smaller or turned faces give unreliable numbers.
MIN_FACE_WIDTH = 50
MIN_SCORE = 0.8


class FaceError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class FaceReader:
    def __init__(self, folder: Path) -> None:
        paths = []
        for model in (FACE_DETECTOR, FACE_RECOGNIZER):
            path = folder / model.filename
            if not path.is_file():
                raise FaceError("model_missing")
            if not is_genuine(path, model.sha256):
                raise FaceError("model_changed")
            paths.append(str(path))
        self._detector: Any = cv2.FaceDetectorYN.create(paths[0], "", (320, 320), MIN_SCORE)
        self._recognizer: Any = cv2.FaceRecognizerSF.create(paths[1], "")

    def find(self, picture: np.ndarray) -> list[np.ndarray]:
        """Faces that are large enough, biggest first."""
        height, width = picture.shape[:2]
        self._detector.setInputSize((width, height))
        _, faces = self._detector.detect(picture)
        usable = [f for f in (faces if faces is not None else []) if f[2] >= MIN_FACE_WIDTH]
        return sorted(usable, key=lambda f: -f[2])

    def describe(self, picture: np.ndarray, face: np.ndarray) -> np.ndarray:
        aligned = self._recognizer.alignCrop(picture, face)
        numbers = self._recognizer.feature(aligned).ravel().astype(np.float32)
        return numbers / max(float(np.linalg.norm(numbers)), 1e-9)

    def enrol(self, picture: np.ndarray) -> np.ndarray:
        """For a portrait. It must show exactly one person."""
        largest = max(picture.shape[:2])
        if largest > 1280:
            scale = 1280 / largest
            picture = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        faces = self.find(picture)
        if not faces:
            raise FaceError("no_face")
        if len(faces) > 1:
            raise FaceError("several_faces")
        return self.describe(picture, faces[0])
