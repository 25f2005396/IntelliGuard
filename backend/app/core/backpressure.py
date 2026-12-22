"""Limits how many requests are worked on at once.

An endpoint runs on one of 40 threads and holds a database connection. Without a limit, requests
that hold a connection wait for a thread while every thread waits for a connection. So there are
fewer requests at work than threads, and fewer than connections. The others wait their turn.
"""

import asyncio

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

AT_ONCE = 24
# For background tasks and live connections, on top of the requests.
SPARE_CONNECTIONS = 16
LONGEST_WAIT = 15.0
# Goes on for hours and holds neither a thread nor a connection. Health must always answer.
UNLIMITED = ("/api/v1/surveillance/stream", "/health/live")


class BackpressureMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._places = asyncio.Semaphore(AT_ONCE)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in UNLIMITED:
            await self.app(scope, receive, send)
            return
        try:
            async with asyncio.timeout(LONGEST_WAIT):
                await self._places.acquire()
        except TimeoutError:
            message = "The server is busy. Try again in a moment."
            error = {"code": "busy", "message": message, "details": None, "request_id": None}
            answer = JSONResponse({"error": error}, 503, headers={"Retry-After": "5"})
            await answer(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self._places.release()
