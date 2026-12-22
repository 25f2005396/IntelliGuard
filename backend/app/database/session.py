"""Engine and session factory."""

from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.backpressure import AT_ONCE, SPARE_CONNECTIONS
from app.core.config import get_settings

# Always enough for every request that is worked on, so that none waits for a connection.
POOL = {"pool_size": 10, "max_overflow": AT_ONCE + SPARE_CONNECTIONS - 10, "pool_timeout": 10}


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    if not settings.is_sqlite:
        return create_engine(settings.database_url, pool_pre_ping=True, **POOL)

    database = make_url(settings.database_url).database
    if database and database != ":memory:":
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(settings.database_url, connect_args={"check_same_thread": False}, **POOL)

    @event.listens_for(engine, "connect")
    def _pragmas(connection, _record) -> None:  # noqa: ANN001
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


def new_session() -> Session:
    return _factory()()


def get_db() -> Iterator[Session]:
    with new_session() as session:
        yield session
