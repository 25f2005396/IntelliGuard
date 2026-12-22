"""Application factory. Run with: uvicorn app.main:create_app --factory --no-proxy-headers

Trust proxy headers only behind a reverse proxy that overwrites X-Forwarded-For; otherwise clients
can forge the address used in the audit log and the rate limiter.
"""

import asyncio
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.exc import DataError, IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from app import __version__
from app.api.deps import AppRuntime, Db
from app.api.routes import (
    analytics,
    auth,
    cameras,
    incidents,
    intelligence,
    people,
    realtime,
    research,
    rules,
    site,
    system,
    users,
)
from app.core.backpressure import BackpressureMiddleware
from app.core.config import BACKEND_DIR, get_settings
from app.core.errors import AppError, NotFound, Unauthorized
from app.core.logging import RequestContextMiddleware, configure_logging, request_id_var
from app.database.session import get_engine, new_session
from app.services import (
    camera_service,
    detection_service,
    evidence_service,
    prometheus,
    research_service,
    system_service,
    tracking_service,
    user_service,
    video_service,
)
from app.services.monitor_service import SystemMonitor
from app.services.runtime import Runtime

logger = logging.getLogger("intelliguard")


def ensure_schema_is_current() -> None:
    head = ScriptDirectory.from_config(Config(BACKEND_DIR / "alembic.ini")).get_current_head()
    with get_engine().connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()
    if current != head:
        raise RuntimeError(
            f"Database is at revision {current}, expected {head}. Run: alembic upgrade head"
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    ensure_schema_is_current()
    with new_session() as db:
        user_service.sync_permissions(db)
        video_service.clean_up(db)
        tracking_service.close_interrupted(db)
        evidence_service.clean_up(db)
        research_service.recover(db)
        app.state.runtime = runtime = Runtime(asyncio.get_running_loop())
        runtime.supervisor.set_detector(detection_service.detector_config(db))
        runtime.reload()
        runtime.monitor = SystemMonitor(partial(system_service.read_sample, runtime=runtime))
        camera_service.resume_enabled(db, runtime.supervisor)
    logger.info("started", extra={"fields": {"version": __version__}})
    yield
    await run_in_threadpool(runtime.close)
    get_engine().dispose()


def _error(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(
        {
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": request_id_var.get(),
            }
        },
        status_code=status,
    )


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    production = settings.environment == "production"
    app = FastAPI(
        title="IntelliGuard X API",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Leaves out the submitted input, which may be a password.
        details = [
            {"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]}
            for e in exc.errors()
        ]
        return _error(422, "validation_error", "Some fields are not valid.", details)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return _error(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(IntegrityError)
    async def integrity_error(_: Request, exc: IntegrityError) -> JSONResponse:
        logger.warning("integrity error: %s", type(exc.orig).__name__)
        return _error(409, "conflict", "This conflicts with a change made at the same time.")

    @app.exception_handler(DataError)
    async def data_error(_: Request, exc: DataError) -> JSONResponse:
        # PostgreSQL refuses, for example, zero bytes in text, which SQLite accepts.
        logger.warning("data error: %s", type(exc.orig).__name__)
        return _error(422, "validation_error", "Some fields are not valid.")

    @app.middleware("http")
    async def unhandled_errors(request: Request, call_next: Any) -> Any:
        try:
            return await call_next(request)
        except Exception:
            logger.exception("unhandled error")
            return _error(500, "internal_error", "Something went wrong on the server.")

    app.add_middleware(BackpressureMiddleware)
    app.add_middleware(RequestContextMiddleware)

    v1 = APIRouter(prefix="/api/v1")
    for module in (
        auth,
        users,
        cameras,
        site,
        rules,
        people,
        incidents,
        intelligence,
        research,
        analytics,
        realtime,
        system,
    ):
        v1.include_router(module.router)
    app.include_router(v1)

    @app.get("/health/live", tags=["health"])
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    def ready(db: Db, runtime: AppRuntime) -> JSONResponse:
        """Not ready when a background task has died, so a supervisor can restart the server."""
        system_service.database_latency_ms(db)
        well = all(w.is_alive for w in runtime.workers())
        return JSONResponse({"status": "ok" if well else "failed"}, 200 if well else 503)

    @app.get("/metrics", tags=["health"], include_in_schema=False)
    def metrics(request: Request, db: Db, runtime: AppRuntime) -> PlainTextResponse:
        token = settings.metrics_token
        if token is None:
            raise NotFound("Not found")
        given = request.headers.get("authorization", "").encode()
        if not secrets.compare_digest(given, f"Bearer {token.get_secret_value()}".encode()):
            raise Unauthorized("A valid token is needed.")
        return PlainTextResponse(
            prometheus.render(db, runtime), media_type="text/plain; version=0.0.4"
        )

    return app
