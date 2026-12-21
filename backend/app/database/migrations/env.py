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
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
