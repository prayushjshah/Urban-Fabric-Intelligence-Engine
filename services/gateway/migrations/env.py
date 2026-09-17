"""Alembic environment for the gateway database (sync engine; async drivers are mapped)."""

from __future__ import annotations

from alembic import context
from pingala_common.config import get_settings
from pingala_gateway.db.migrate import sync_url
from pingala_gateway.db.models import Base
from sqlalchemy import create_engine, pool

config = context.config
url: str = config.attributes.get("url") or sync_url(get_settings().database_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
