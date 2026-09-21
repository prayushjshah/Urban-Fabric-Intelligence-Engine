"""Alembic migrations (T024) on SQLite: upgrade, match the models, downgrade."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from pingala_gateway.db.migrate import check_connection, downgrade, upgrade
from pingala_gateway.db.models import TENANT_TABLES, Base
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError


def test_upgrade_head_matches_models_and_downgrades(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{(tmp_path / 'm.db').as_posix()}"
    upgrade(url)
    engine = create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
        tables = set(inspect(conn).get_table_names())
        assert {"organisations", "users", "memberships", *TENANT_TABLES} <= tables
        version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
        assert version == "0007_edit_feedback"
    downgrade(url, "base")
    with engine.connect() as conn:
        assert set(inspect(conn).get_table_names()) == {"alembic_version"}
    engine.dispose()


def test_brief_reading_migration_keeps_existing_rows(tmp_path: Path) -> None:
    """0005 (RFC-0003): existing projects and briefs become ``standard`` with no reading; the
    constraint refuses unknown levels; downgrade drops the columns and keeps the rows."""
    db = (tmp_path / "b.db").as_posix()
    url = f"sqlite+aiosqlite:///{db}"
    upgrade(url, "0004_org_capabilities")
    engine = create_engine(f"sqlite:///{db}")
    now = "2026-09-18 00:00:00"
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"INSERT INTO organisations (id, name, training_opt_in, created_at) "
            f"VALUES ('o1', 'Studio', 0, '{now}')"
        )
        conn.exec_driver_sql(
            f"INSERT INTO users (id, subject, preferences, created_at) "
            f"VALUES ('u1', 'dev|u1', '{{}}', '{now}')"
        )
        conn.exec_driver_sql(
            f"INSERT INTO projects (id, org_id, name, units, created_by, created_at) "
            f"VALUES ('p1', 'o1', 'Old', 'metric', 'u1', '{now}')"
        )
        conn.exec_driver_sql(
            f"INSERT INTO briefs (id, project_id, org_id, text, language, reference_sample_ids, "
            f"created_by, created_at) VALUES ('b1', 'p1', 'o1', 'Old brief', 'en', '[]', 'u1', "
            f"'{now}')"
        )
    upgrade(url)
    with engine.connect() as conn:
        row = conn.exec_driver_sql("SELECT confidentiality, reading FROM briefs").one()
        assert tuple(row) == ("standard", None)
        assert conn.exec_driver_sql("SELECT confidentiality FROM projects").scalar() == "standard"
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.exec_driver_sql("UPDATE briefs SET confidentiality = 'secret'")
    downgrade(url, "0004_org_capabilities")
    with engine.connect() as conn:
        columns = {c["name"] for c in inspect(conn).get_columns("briefs")}
        assert "reading" not in columns and "confidentiality" not in columns
        assert conn.exec_driver_sql("SELECT text FROM briefs").scalar() == "Old brief"
    engine.dispose()


def test_project_resume_migration_keeps_existing_rows(tmp_path: Path) -> None:
    """0006 (T043): existing projects get no recorded position (resume derives it); the step
    must be a journey step; downgrade drops the columns and keeps the rows."""
    db = (tmp_path / "r.db").as_posix()
    url = f"sqlite+aiosqlite:///{db}"
    upgrade(url, "0005_brief_reading")
    engine = create_engine(f"sqlite:///{db}")
    now = "2026-09-18 00:00:00"
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"INSERT INTO organisations (id, name, training_opt_in, created_at) "
            f"VALUES ('o1', 'Studio', 0, '{now}')"
        )
        conn.exec_driver_sql(
            f"INSERT INTO users (id, subject, preferences, created_at) "
            f"VALUES ('u1', 'dev|u1', '{{}}', '{now}')"
        )
        conn.exec_driver_sql(
            f"INSERT INTO projects (id, org_id, name, units, confidentiality, created_by, "
            f"created_at) VALUES ('p1', 'o1', 'Old', 'metric', 'restricted', 'u1', '{now}')"
        )
    upgrade(url)
    with engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT name, confidentiality, current_step, current_intent_id, current_variant_id, "
            "state_updated_at FROM projects"
        ).one()
        assert tuple(row) == ("Old", "restricted", None, None, None, None)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"UPDATE projects SET current_step = 'refine', current_variant_id = 'v1', "
            f"state_updated_at = '{now}'"
        )
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.exec_driver_sql("UPDATE projects SET current_step = 'lunch'")
    downgrade(url, "0005_brief_reading")
    with engine.connect() as conn:
        columns = {c["name"] for c in inspect(conn).get_columns("projects")}
        assert not columns & {"current_step", "current_intent_id", "current_variant_id"}
        assert "state_updated_at" not in columns
        row = conn.exec_driver_sql("SELECT name, confidentiality FROM projects").one()
        assert tuple(row) == ("Old", "restricted")
    engine.dispose()


def test_edit_feedback_migration_turns_pooling_on_by_default(tmp_path: Path) -> None:
    """0007 (constitution VIII 2.1.2): existing organisations pool edit feedback (the column is
    now the per-organisation opt-out), new ones default to on; downgrade drops the tables."""
    db = (tmp_path / "e.db").as_posix()
    url = f"sqlite+aiosqlite:///{db}"
    upgrade(url, "0006_project_resume")
    engine = create_engine(f"sqlite:///{db}")
    now = "2026-09-21 00:00:00"
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"INSERT INTO organisations (id, name, training_opt_in, created_at) "
            f"VALUES ('o1', 'Old', 0, '{now}')"
        )
    upgrade(url)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"INSERT INTO organisations (id, name, created_at) VALUES ('o2', 'New', '{now}')"
        )
        rows = conn.exec_driver_sql(
            "SELECT id, training_opt_in FROM organisations ORDER BY id"
        ).all()
        assert [tuple(r) for r in rows] == [("o1", 1), ("o2", 1)]
        assert {"edit_turns", "edit_feedback"} <= set(inspect(conn).get_table_names())
    downgrade(url, "0006_project_resume")
    with engine.connect() as conn:
        assert "edit_feedback" not in set(inspect(conn).get_table_names())
    engine.dispose()


def test_rls_migration_tables_have_org_id() -> None:
    for table in TENANT_TABLES:
        assert "org_id" in Base.metadata.tables[table].columns


def test_check_connection_reports_unreachable_postgres() -> None:
    reason = check_connection("postgresql+psycopg://u:p@127.0.0.1:1/none", timeout_s=1)
    assert reason is not None
    assert check_connection("sqlite+aiosqlite:///:memory:") is None
