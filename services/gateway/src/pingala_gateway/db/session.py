"""Async database access. PostgreSQL in production (``postgresql+psycopg://``), SQLite in dev/tests
(``sqlite+aiosqlite:///``). Row-level security context is applied only on PostgreSQL."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pingala_gateway.db.models import Base

RLS_SETTING = "pingala.org_ids"


def ensure_sqlite_dir(url: str) -> None:
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database not in (None, "", ":memory:"):
        Path(parsed.database).expanduser().parent.mkdir(parents=True, exist_ok=True)


class Database:
    def __init__(self, url: str, *, echo: bool = False) -> None:
        self.url = url
        ensure_sqlite_dir(url)
        self.engine = create_async_engine(url, echo=echo)
        self.dialect = self.engine.dialect.name
        if self.dialect == "sqlite":

            @event.listens_for(self.engine.sync_engine, "connect")
            def _fk_on(dbapi_connection: Any, _: Any) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            yield session

    async def create_all(self) -> None:
        """Create tables directly from models (tests). Use Alembic migrations everywhere else."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()


async def set_tenant_context(session: AsyncSession, org_ids: Iterable[str]) -> None:
    """Scope the current transaction to the caller's organisations (PostgreSQL RLS)."""
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config(:name, :value, true)"),
            {"name": RLS_SETTING, "value": ",".join(sorted(org_ids))},
        )


def iso(value: datetime) -> str:
    """UTC ISO-8601 with ``Z`` (SQLite drops tzinfo on read)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
