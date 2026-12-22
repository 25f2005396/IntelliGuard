"""Long-lived connections. They never hold a database session open."""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from starlette.concurrency import run_in_threadpool

from app.api.deps import AppRuntime, bearer
from app.core.errors import AppError, Forbidden, Invalid, Unauthorized
from app.core.permissions import Perm
from app.database.session import new_session
from app.services import auth_service
from app.services.realtime import Client, message
from app.vision import protocol

router = APIRouter(tags=["realtime"])
MAX_STREAM_CAMERAS = 16
# How soon a deactivated user or revoked session loses a connection that is already open.
RECHECK_INTERVAL = 10.0


def _open(token: str) -> uuid.UUID:
    with new_session() as db:
        session = auth_service.authenticate(db, token)
        if Perm.CAMERAS_VIEW not in session.user.role.permission_keys:
            raise Forbidden("Your role does not allow this action.")
        return session.id


def _still_allowed(session_id: uuid.UUID) -> bool:
    with new_session() as db:
        return auth_service.session_has_permission(db, session_id, Perm.CAMERAS_VIEW)


@router.get("/surveillance/stream", response_class=StreamingResponse)
async def stream(
    runtime: AppRuntime,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    cameras: Annotated[str, Query(description="Camera IDs, separated by commas")] = "",
    variant: Literal["preview", "full"] = "preview",
) -> StreamingResponse:
    """Live video of several cameras over one response, because browsers limit connections.

    The body is a sequence of messages as defined in app/vision/protocol.py: a JSON header and a
    JPEG image. A message without an image keeps the connection alive.
    """
    if credentials is None:
        raise Unauthorized("Sign in to continue.")
    session_id = await run_in_threadpool(_open, credentials.credentials)
    try:
        camera_ids = list(dict.fromkeys(str(uuid.UUID(c)) for c in cameras.split(",") if c))
    except ValueError as error:
        raise Invalid("Camera IDs are not valid.") from error
    if not 1 <= len(camera_ids) <= MAX_STREAM_CAMERAS:
        raise Invalid(f"Choose 1 to {MAX_STREAM_CAMERAS} cameras.")

    async def body() -> AsyncIterator[bytes]:
        checked_at = time.monotonic()
        # Sent at once, so the viewer knows that the connection works before the first frame.
        yield protocol.encode({"type": "ping"})
        frames = runtime.frames.frames(camera_ids, variant)
        try:
            async for frame in frames:
                if time.monotonic() - checked_at > RECHECK_INTERVAL:
                    checked_at = time.monotonic()
                    if not await run_in_threadpool(_still_allowed, session_id):
                        return
                yield protocol.encode(*frame) if frame else protocol.encode({"type": "ping"})
        finally:
            await frames.aclose()

    return StreamingResponse(
        body(),
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )


@router.websocket("/ws")
async def websocket(socket: WebSocket) -> None:
    """Live messages. The first message must be {"token": "<access token>"}.

    Later messages choose the cameras whose tracks are sent: {"watch": ["<camera id>"]}.

    The token goes in a message rather than the URL, because URLs end up in logs.
    """
    runtime = socket.app.state.runtime
    await socket.accept()
    try:
        first = await asyncio.wait_for(socket.receive_json(), 5)
        session_id = await run_in_threadpool(_open, str(first["token"]))
    except WebSocketDisconnect:
        return
    except AppError, KeyError, TypeError, ValueError, TimeoutError:
        await socket.close(4401)
        return

    client = runtime.messages.join()
    gone = asyncio.create_task(_read_choices(socket, client))
    try:
        # Joined before the snapshot, so no change can fall between the two.
        statuses = [s.model_dump() for s in runtime.supervisor.statuses()]
        await socket.send_json(message("camera.status", "snapshot", statuses))
        detector = runtime.supervisor.detector.model_dump()
        await socket.send_json(message("detector.status", "update", detector))
        checked_at = time.monotonic()
        while not gone.done():
            if time.monotonic() - checked_at > RECHECK_INTERVAL:
                checked_at = time.monotonic()
                if not await run_in_threadpool(_still_allowed, session_id):
                    await socket.close(4401)
                    return
            waiting = asyncio.create_task(client.get())
            await asyncio.wait({waiting, gone}, timeout=5, return_when=asyncio.FIRST_COMPLETED)
            if not waiting.done():
                waiting.cancel()
                continue
            item = waiting.result()
            if item is None:
                await socket.close(1013)
                return
            await socket.send_json(item)
    except WebSocketDisconnect, RuntimeError:
        pass  # The browser left while a message was being sent.
    finally:
        gone.cancel()
        runtime.messages.leave(client)


async def _read_choices(socket: WebSocket, client: Client) -> None:
    """Runs until the browser disconnects."""
    try:
        while True:
            try:
                wanted = json.loads(await socket.receive_text())["watch"]
                client.watching = frozenset(str(uuid.UUID(c)) for c in wanted[:MAX_STREAM_CAMERAS])
            except KeyError, ValueError, TypeError, AttributeError:
                continue  # Not a message this endpoint understands.
    except WebSocketDisconnect, RuntimeError:
        return
