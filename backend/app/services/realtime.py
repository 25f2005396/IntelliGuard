"""Fans live data out to browsers: status messages over WebSocket, frames over HTTP.

Both hubs belong to the event loop. Other threads hand data over with call_soon_threadsafe.
"""

import asyncio
import logging
from collections import Counter, deque
from collections.abc import AsyncIterator, Callable, Iterable
from typing import Any

from app.core.permissions import Perm
from app.database.base import utcnow

logger = logging.getLogger("intelliguard.realtime")
Frame = tuple[dict[str, Any], bytes]


def message(channel: str, kind: str, data: Any) -> dict[str, Any]:
    return {"channel": channel, "type": kind, "at": utcnow().isoformat(), "data": data}


class Client:
    """What waits to be sent to one browser."""

    MAX_WAITING = 200

    def __init__(self, permissions: frozenset[str]) -> None:
        self.permissions = permissions
        self._messages: deque[dict[str, Any]] = deque()
        # Only the newest tracks of each camera, so a slow browser skips some and never lags.
        self._tracks: dict[str, dict[str, Any]] = {}
        self._ready = asyncio.Event()
        self.watching: frozenset[str] = frozenset()
        self.too_slow = False

    def put(self, item: dict[str, Any]) -> None:
        if len(self._messages) >= self.MAX_WAITING:
            self.too_slow = True
        else:
            self._messages.append(item)
        self._ready.set()

    def put_tracks(self, camera_id: str, item: dict[str, Any]) -> None:
        if camera_id in self.watching and Perm.CAMERAS_VIEW in self.permissions:
            self._tracks[camera_id] = item
            self._ready.set()

    async def get(self) -> dict[str, Any] | None:
        """The next message, or None when this client could not keep up."""
        while not self.too_slow:
            if self._messages:
                return self._messages.popleft()
            if self._tracks:
                return self._tracks.pop(next(iter(self._tracks)))
            self._ready.clear()
            await self._ready.wait()
        return None


class MessageHub:
    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._clients: set[Client] = set()

    def publish(self, item: dict[str, Any], permission: Perm) -> None:
        """Send to everyone who has the permission. Safe from any thread, like publish_tracks."""
        self._call(self._deliver, item, permission)

    def publish_tracks(
        self, camera_id: str, item: dict[str, Any], names: dict[int, tuple[str, float]]
    ) -> None:
        """`names` of enrolled people go only to those who may see them."""
        named = None
        if names:
            data = item["data"]
            tracks = [
                t | {"name": names[t["number"]][0]} if t["number"] in names else t
                for t in data["tracks"]
            ]
            named = item | {"data": data | {"tracks": tracks}}
        self._call(self._deliver_tracks, camera_id, item, named)

    def _call(self, function: Callable[..., None], *arguments: Any) -> None:
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(function, *arguments)

    def _deliver(self, item: dict[str, Any], permission: Perm) -> None:
        for client in self._clients:
            if permission in client.permissions:
                client.put(item)

    def _deliver_tracks(
        self, camera_id: str, item: dict[str, Any], named: dict[str, Any] | None
    ) -> None:
        for client in self._clients:
            may_know = named is not None and Perm.IDENTITIES_VIEW in client.permissions
            client.put_tracks(camera_id, named if may_know and named else item)

    def join(self, permissions: frozenset[str]) -> Client:
        client = Client(permissions)
        self._clients.add(client)
        return client

    def leave(self, client: Client) -> None:
        self._clients.discard(client)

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
