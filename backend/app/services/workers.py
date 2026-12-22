"""What is known about each background thread."""

import queue
import threading
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Worker:
    name: str
    thread: threading.Thread
    waiting: queue.Queue[Any] | None = None

    @property
    def is_alive(self) -> bool:
        return self.thread.is_alive()

    @property
    def queued(self) -> int | None:
        return self.waiting.qsize() if self.waiting is not None else None

    @property
    def capacity(self) -> int | None:
        """None when there is no fixed limit."""
        return (self.waiting.maxsize or None) if self.waiting is not None else None
