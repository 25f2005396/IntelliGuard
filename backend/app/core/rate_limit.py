"""Sliding-window limiter held in memory. Valid for a single API process only."""

import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, window_seconds: float = 60.0, max_keys: int = 10_000) -> None:
        self._window = window_seconds
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        cutoff = now - self._window
        with self._lock:
            if len(self._hits) >= self._max_keys:
                self._hits = {k: h for k, h in self._hits.items() if h and h[-1] > cutoff}
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


auth_limiter = RateLimiter()
