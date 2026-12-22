"""Counts and timings of this process, and errors grouped by where they happen.

Texts of errors are kept as they stand in the code, without the values filled in, because values may
hold addresses or names.
"""

import logging
import threading
import time
import traceback
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

WINDOW = 300.0
MAX_SAMPLES = 5000
MAX_GROUPS = 200


class Timings:
    """Times of the last five minutes, and totals since the start."""

    def __init__(self) -> None:
        self._recent: deque[tuple[float, float]] = deque(maxlen=MAX_SAMPLES)
        self._lock = threading.Lock()
        self.count = 0
        self.sum = 0.0

    def add(self, seconds: float) -> None:
        with self._lock:
            self._recent.append((time.monotonic(), seconds))
            self.count += 1
            self.sum += seconds

    def recent(self) -> list[float]:
        """In order of size."""
        oldest = time.monotonic() - WINDOW
        with self._lock:
            while self._recent and self._recent[0][0] < oldest:
                self._recent.popleft()
            return sorted(value for _, value in self._recent)


def quantile(values: list[float], share: float) -> float | None:
    return values[min(len(values) - 1, int(share * len(values)))] if values else None


@dataclass
class ErrorGroup:
    logger: str
    message: str
    exception: str | None
    location: str
    count: int = 0
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)


class Telemetry:
    def __init__(self) -> None:
        self.requests = Timings()
        # From the picture that shows something to the alert that is sent out.
        self.alerts = Timings()
        self.failed_requests = 0
        self.errors = 0
        self._groups: dict[tuple[str, str, str | None, str], ErrorGroup] = {}
        self._lock = threading.Lock()

    def request(self, status: int, seconds: float) -> None:
        self.requests.add(seconds)
        if status >= 500:
            self.failed_requests += 1

    def error(self, record: logging.LogRecord) -> None:
        kind, place = None, f"{record.filename}:{record.lineno}"
        if record.exc_info and record.exc_info[0]:
            kind = record.exc_info[0].__name__
            frames = traceback.extract_tb(record.exc_info[2])
            own = [f for f in frames if "site-packages" not in f.filename] or frames
            if own:
                place = f"{Path(own[-1].filename).name}:{own[-1].lineno} in {own[-1].name}"
        key = (record.name, str(record.msg)[:300], kind, place[:200])
        with self._lock:
            self.errors += 1
            group = self._groups.get(key)
            if group is None:
                if len(self._groups) >= MAX_GROUPS:
                    return
                group = self._groups[key] = ErrorGroup(*key)
            group.count += 1
            group.last_seen = time.time()

    def take_errors(self) -> list[ErrorGroup]:
        """What came up since the last call."""
        with self._lock:
            groups, self._groups = list(self._groups.values()), {}
        return groups


telemetry = Telemetry()


class ErrorHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            telemetry.error(record)
        except Exception:
            self.handleError(record)
