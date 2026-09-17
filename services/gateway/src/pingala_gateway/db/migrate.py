"""Alembic helpers used by ``pingala db migrate`` and tests."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from pingala_gateway.db.session import ensure_sqlite_dir

#: services/gateway (this file is services/gateway/src/pingala_gateway/db/migrate.py)
GATEWAY_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = GATEWAY_ROOT / "migrations"


def sync_url(url: str) -> str:
    """Alembic runs synchronously: map async drivers to their sync counterparts."""
    parsed = make_url(url)
    driver = parsed.drivername
    mapping = {"sqlite+aiosqlite": "sqlite", "postgresql+asyncpg": "postgresql+psycopg"}
    return parsed.set(drivername=mapping.get(driver, driver)).render_as_string(hide_password=False)


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["url"] = sync_url(url)
    return config


def check_connection(url: str, timeout_s: int = 5) -> str | None:
    """Return ``None`` if the database answers, else a short reason."""
    ensure_sqlite_dir(url)
    target = sync_url(url)
    connect_args = {"connect_timeout": timeout_s} if target.startswith("postgresql") else {}
    try:
        engine = create_engine(target, connect_args=connect_args)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
    except Exception as exc:
        return f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
    return None


def upgrade(url: str, revision: str = "head") -> None:
    ensure_sqlite_dir(url)
    command.upgrade(alembic_config(url), revision)


def downgrade(url: str, revision: str) -> None:
    command.downgrade(alembic_config(url), revision)
