from alembic import context

import app.models  # noqa: F401  (registers the tables)
from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_engine

options = {"target_metadata": Base.metadata, "render_as_batch": True, "compare_type": True}

if context.is_offline_mode():
    context.configure(url=get_settings().database_url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    with get_engine().connect() as connection:
        sqlite = connection.connection.driver_connection if get_settings().is_sqlite else None
        if sqlite:
            # SQLite changes a table by copying and dropping it. With foreign keys on, dropping
            # cameras or users would silently delete every row that refers to them.
            sqlite.execute("PRAGMA foreign_keys=OFF")
        try:
            context.configure(connection=connection, **options)
            with context.begin_transaction():
                context.run_migrations()
            if sqlite and (broken := sqlite.execute("PRAGMA foreign_key_check").fetchall()):
                raise RuntimeError(f"Broken references after the migration: {broken[:5]}")
        finally:
            if sqlite:
                sqlite.execute("PRAGMA foreign_keys=ON")
