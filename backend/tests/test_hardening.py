"""Hostile input to every endpoint. Nothing may crash, leak or reach another place."""

import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from urllib.parse import quote

import pytest

from app.core import backpressure

ANY = "00000000-0000-0000-0000-000000000000"
ENDLESS = {"/api/v1/surveillance/stream"}
HOSTILE = [
    "' OR '1'='1",
    '"; DROP TABLE users; --',
    "../../../../Windows/win.ini",
    "..%2f..%2fetc%2fpasswd",
    "<script>alert(1)</script>",
    "\x00",
    "\U0001f600" * 200,
    "9" * 400,
    "-1",
    "NaN",
    "1e999",
    "{{7*7}}${7*7}%s%n",
    "2026-13-45T99:99:99",
    "0001-01-01T00:00:00+14:00",
    "9999-12-31T23:59:59-12:00",
]
BODIES = [
    b"",
    b"{",
    b"null",
    b"[]",
    b'"text"',
    b"{}",
    b"\xff\xfe\x00",
    b"[" * 5000 + b"]" * 5000,
    b'{"name": {"$gt": ""}, "id": [1, 2], "url": 1e999}',
]


def everything(app):
    """Method, address with placeholders, names of the parameters."""
    for path, methods in app.openapi()["paths"].items():
        for method, details in methods.items():
            if path not in ENDLESS and path.startswith("/api/"):
                yield method.upper(), path, details.get("parameters", [])


@pytest.fixture
def quiet(app, admin):
    """An address of the test server, so that error answers are seen and not raised."""
    admin.http._transport.raise_server_exceptions = False
    return admin.http


def refused_well(response, where):
    assert response.status_code < 500, f"{where}: {response.status_code} {response.text[:300]}"
    for secret in ("Traceback", "sqlalchemy", "SELECT ", "D:\\", "/app/"):
        assert secret not in response.text, where


def test_hostile_addresses_are_refused(app, quiet):
    checked = 0
    for method, path, parameters in everything(app):
        inside = [p["name"] for p in parameters if p["in"] == "path"]
        query = [p["name"] for p in parameters if p["in"] == "query"]
        plain = re.sub(r"\{\w+\}", ANY, path)
        for text in HOSTILE:
            if inside:
                url = re.sub(r"\{\w+\}", lambda _, t=text: quote(t, safe=""), path)
                refused_well(quiet.request(method, url), f"{method} {path} {text!r}")
            if query and method == "GET":
                params = dict.fromkeys(query, text)
                refused_well(quiet.get(plain, params=params), f"GET {path} all={text!r}")
                for name in query:
                    refused_well(quiet.get(plain, params={name: text}), f"{path} {name}={text!r}")
            checked += 1
    assert checked > 1000


def test_hostile_bodies_are_refused(app, quiet):
    skipped = {"/api/v1/auth/logout"}
    for method, path, _ in everything(app):
        if method == "GET" or path in skipped:
            continue
        url = re.sub(r"\{\w+\}", ANY, path)
        for body in BODIES:
            headers = {"Content-Type": "application/json"}
            response = quiet.request(method, url, content=body, headers=headers)
            refused_well(response, f"{method} {path} {body[:40]!r}")


def test_answers_carry_no_server_details(client):
    response = client.get("/api/v1/none")
    assert response.status_code == 404
    assert "x-powered-by" not in response.headers


def test_pages_of_the_interface_are_not_shared_or_guessed(client):
    for path in ("/.env", "/storage/intelliguard.db", "/api/v1/../../.env", "/metrics"):
        assert client.get(path).status_code == 404


def test_many_requests_at_once_do_not_lock_the_server(client, admin):
    """Requests with a database connection once waited for a thread, while every thread waited for
    a connection. Nothing was answered for 30 seconds."""
    started = time.monotonic()
    with ThreadPoolExecutor(120) as pool:
        headers = {"Authorization": admin.http.headers["Authorization"]}
        ask = partial(client.get, "/api/v1/cameras", headers=headers)
        answers = list(pool.map(lambda _: ask().status_code, range(360)))
    assert set(answers) == {200}
    assert time.monotonic() - started < 20


def test_a_busy_server_says_so(monkeypatch):
    monkeypatch.setattr(backpressure, "LONGEST_WAIT", 0.05)
    monkeypatch.setattr(backpressure, "AT_ONCE", 1)

    async def ask(app, path="/api/v1/cameras"):
        sent = []

        async def send(message):
            sent.append(message)

        await app({"type": "http", "path": path}, None, send)
        return sent[0]["status"] if sent else "passed"

    async def run():
        release = asyncio.Event()

        async def slow(scope, receive, send):
            await release.wait()

        app = backpressure.BackpressureMiddleware(slow)
        first = asyncio.create_task(ask(app))
        await asyncio.sleep(0)
        busy = await ask(app)
        release.set()
        return busy, await ask(app, "/health/live"), await first, await ask(app)

    assert asyncio.run(run()) == (503, "passed", "passed", "passed")
