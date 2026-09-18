"""Data Hub database: synchronous SQLAlchemy engine, sessions and Alembic migrations.

Dev uses SQLite at ``<DATA_ROOT>/datahub.db`` (``Settings.datahub_db_url``); production points
``DATAHUB_DATABASE_URL`` at Postgres. Stage work runs in worker threads, so SQLite connections are
shared across threads (``check_same_thread=False``) with WAL journaling.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from pingala_datahub.models import DataHubSession

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def sync_url(url: str) -> str:
    parsed = make_url(url)
    mapping = {"sqlite+aiosqlite": "sqlite", "postgresql+asyncpg": "postgresql+psycopg"}
    driver = mapping.get(parsed.drivername, parsed.drivername)
    return parsed.set(drivername=driver).render_as_string(hide_password=False)


def _ensure_sqlite_dir(url: str) -> None:
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database not in (None, "", ":memory:"):
        Path(str(parsed.database)).parent.mkdir(parents=True, exist_ok=True)


def make_engine(url: str) -> Engine:
    url = sync_url(url)
    _ensure_sqlite_dir(url)
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


class Database:
    """Engine plus a session factory bound to it."""

    def __init__(self, url: str) -> None:
        self.url = sync_url(url)
        self.engine = make_engine(self.url)
        self._factory = sessionmaker(self.engine, class_=DataHubSession, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[DataHubSession]:
        """A transaction: commits on success, rolls back on error."""
        session = self._factory()
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def migrate(self, data_root: str | Path | None = None) -> None:
        """Upgrade to head. ``data_root`` (``DATA_ROOT``) lets data migrations map stored local
        paths to ``store://`` keys exactly (0003, RFC-0005)."""
        upgrade(self.url, data_root=data_root)

    def dispose(self) -> None:
        self.engine.dispose()


def alembic_config(url: str, data_root: str | Path | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["url"] = sync_url(url)
    if data_root is not None:
        config.attributes["data_root"] = str(data_root)
    return config


def upgrade(url: str, revision: str = "head", data_root: str | Path | None = None) -> None:
    _ensure_sqlite_dir(sync_url(url))
    command.upgrade(alembic_config(url, data_root), revision)


def downgrade(url: str, revision: str, data_root: str | Path | None = None) -> None:
    command.downgrade(alembic_config(url, data_root), revision)
