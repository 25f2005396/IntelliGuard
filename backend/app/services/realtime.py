"""Fans live data out to browsers: status messages over WebSocket, frames over HTTP.

Both hubs belong to the event loop. Other threads hand data over with call_soon_threadsafe.
"""

import asyncio
import logging
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterable
from typing import Any

from app.database.base import utcnow

logger = logging.getLogger("intelliguard.realtime")
Frame = tuple[dict[str, Any], bytes]


def message(channel: str, kind: str, data: Any) -> dict[str, Any]:
    return {"channel": channel, "type": kind, "at": utcnow().isoformat(), "data": data}


class MessageHub:
    QUEUE_SIZE = 200

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._clients: set[asyncio.Queue[dict[str, Any] | None]] = set()

    def publish(self, item: dict[str, Any]) -> None:
        """Safe to call from any thread."""
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._deliver, item)

    def _deliver(self, item: dict[str, Any]) -> None:
        for queue in list(self._clients):
            if queue.full():
                # Disconnect a client that cannot keep up. It gets a full snapshot on return.
                self._clients.discard(queue)
                queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(item)

    def join(self) -> asyncio.Queue[dict[str, Any] | None]:
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(self.QUEUE_SIZE)
        self._clients.add(queue)
        return queue

    def leave(self, queue: asyncio.Queue[dict[str, Any] | None]) -> None:
        self._clients.discard(queue)

    @property
    def client_count(self) -> int:
        return len(self._clients)


class FrameHub:
    """Holds only the newest frame of each stream, so slow viewers skip frames and never lag."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        watch: Callable[[str, Iterable[str]], None],
    ) -> None:
        self._loop = loop
        self._watch = watch
        self._latest: dict[tuple[str, str], Frame] = {}
        self._viewers: Counter[tuple[str, str]] = Counter()
        self._wakers: set[asyncio.Event] = set()

    def publish(self, header: dict[str, Any], jpeg: bytes) -> None:
        """Safe to call from any thread."""
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._store, header, jpeg)

    def _store(self, header: dict[str, Any], jpeg: bytes) -> None:
        key = (header["camera_id"], header["variant"])
        if self._viewers[key]:
            self._latest[key] = (header, jpeg)
            for waker in self._wakers:
                waker.set()

    async def frames(
        self, camera_ids: list[str], variant: str, idle_after: float = 5.0
    ) -> AsyncIterator[Frame | None]:
        """Yield frames as they arrive, or None when nothing came for a while."""
        keys = [(camera_id, variant) for camera_id in camera_ids]
        sent: dict[tuple[str, str], Frame] = {}
        waker = asyncio.Event()
        self._wakers.add(waker)
        for key in keys:
            self._viewers[key] += 1
            if self._viewers[key] == 1:
                self._update_watch(key[0])
        try:
            while True:
                waker.clear()
                for key in keys:
                    frame = self._latest.get(key)
                    # Compared by identity, because sequence numbers restart with the camera.
                    if frame is not None and sent.get(key) is not frame:
                        sent[key] = frame
                        yield frame
                try:
                    await asyncio.wait_for(waker.wait(), idle_after)
                except TimeoutError:
                    yield None
        finally:
            self._wakers.discard(waker)
            for key in keys:
                self._viewers[key] -= 1
                if not self._viewers[key]:
                    del self._viewers[key]
                    self._latest.pop(key, None)
                    self._update_watch(key[0])

    def _update_watch(self, camera_id: str) -> None:
        self._watch(camera_id, [v for (c, v), n in self._viewers.items() if c == camera_id and n])

    @property
    def viewer_count(self) -> int:
        return len(self._wakers)
