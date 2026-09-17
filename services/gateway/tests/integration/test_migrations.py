"""Alembic migrations (T024) on SQLite: upgrade, match the models, downgrade."""

from __future__ import annotations

from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from pingala_gateway.db.migrate import check_connection, downgrade, upgrade
from pingala_gateway.db.models import TENANT_TABLES, Base
from sqlalchemy import create_engine, inspect


def test_upgrade_head_matches_models_and_downgrades(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{(tmp_path / 'm.db').as_posix()}"
    upgrade(url)
    engine = create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
        tables = set(inspect(conn).get_table_names())
        assert {"organisations", "users", "memberships", *TENANT_TABLES} <= tables
        version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
        assert version == "0003_row_level_security"
    downgrade(url, "base")
    with engine.connect() as conn:
        assert set(inspect(conn).get_table_names()) == {"alembic_version"}
    engine.dispose()


def test_rls_migration_tables_have_org_id() -> None:
    for table in TENANT_TABLES:
        assert "org_id" in Base.metadata.tables[table].columns


def test_check_connection_reports_unreachable_postgres() -> None:
    reason = check_connection("postgresql+psycopg://u:p@127.0.0.1:1/none", timeout_s=1)
    assert reason is not None
    assert check_connection("sqlite+aiosqlite:///:memory:") is None
