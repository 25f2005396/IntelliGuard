"""Opens webcams, network streams and video files.

Raised errors are short codes. Messages from OpenCV and FFmpeg can contain camera passwords.
"""

import socket
import sys
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import cv2
import numpy as np

CONNECT_TIMEOUT = 5.0
READ_TIMEOUT_MS = 8000
DEFAULT_PORTS = {"rtsp": 554, "rtsps": 322, "http": 80, "https": 443}


class SourceError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Source:
    kind: Literal["webcam", "network", "video"]
    index: int = 0
    url: str = ""
    path: str = ""
    loop: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Source:
        return cls(**data)

    @property
    def is_live(self) -> bool:
        return self.kind != "video"


def open_source(source: Source) -> tuple[cv2.VideoCapture, np.ndarray]:
    """Return the capture and its first frame, which proves that the source delivers video."""
    timeouts = [
        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
        READ_TIMEOUT_MS,
        cv2.CAP_PROP_READ_TIMEOUT_MSEC,
        READ_TIMEOUT_MS,
    ]
    if source.kind == "webcam":
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
        capture = cv2.VideoCapture(source.index, backend)
        # Without a request, many webcams deliver only 640x480. Uncompressed 720p is often slow.
        capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"MJPG"))
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        failure = "device_unavailable"
    elif source.kind == "network":
        _check_reachable(source.url)
        capture = cv2.VideoCapture(source.url, cv2.CAP_FFMPEG, timeouts)
        failure = "stream_refused"
    else:
        capture = cv2.VideoCapture(source.path, cv2.CAP_FFMPEG)
        failure = "file_unreadable"

    ok, frame = capture.read() if capture.isOpened() else (False, None)
    if not ok or frame is None:
        capture.release()
        raise SourceError(failure)
    return capture, frame


def _check_reachable(url: str) -> None:
    """Tell a wrong address apart from a stream that refuses us."""
    parts = urlsplit(url)
    try:
        address = (parts.hostname or "", parts.port or DEFAULT_PORTS[parts.scheme])
        socket.create_connection(address, CONNECT_TIMEOUT).close()
    except (OSError, KeyError, ValueError) as error:
        raise SourceError("host_unreachable") from error


def fit_width(frame: np.ndarray, max_width: int) -> np.ndarray:
    height, width = frame.shape[:2]
    if width <= max_width:
        return frame
    size = (max_width, max(1, round(height * max_width / width)))
    return cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


def to_jpeg(frame: np.ndarray, quality: int) -> bytes:
    ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise SourceError("encode_failed")
    return data.tobytes()
