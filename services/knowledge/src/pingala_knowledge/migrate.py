"""Plain-SQL migrations for the knowledge schema (``services/knowledge/migrations/NNNN_*.sql``).

Statements are split with pglast (libpg_query, the real PostgreSQL parser), so a file that does not
parse is rejected before it reaches a database.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pglast

if TYPE_CHECKING:
    import psycopg

_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def migrations_dir() -> Path:
    # src/pingala_knowledge/migrate.py -> services/knowledge/migrations
    return Path(__file__).resolve().parents[2] / "migrations"


def migration_files(directory: Path | None = None) -> list[Path]:
    """Migration files sorted by number; raises on bad names, gaps or duplicates."""
    files = sorted((directory or migrations_dir()).glob("*.sql"))
    numbers: list[int] = []
    for f in files:
        m = _NAME.match(f.name)
        if not m:
            raise ValueError(f"bad migration file name: {f.name} (expected NNNN_name.sql)")
        numbers.append(int(m.group(1)))
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(f"migration numbers must be 1..N without gaps, got {numbers}")
    return files


def split_statements(sql: str) -> list[str]:
    """Split a SQL script into statements (raises ``pglast.parser.ParseError`` if invalid)."""
    return [s.strip() for s in pglast.split(sql) if s.strip()]


def apply_migrations(conn: psycopg.Connection[Any], directory: Path | None = None) -> list[str]:
    """Apply pending migrations, one transaction per file. Returns applied versions."""
    applied: list[str] = []
    files = migration_files(directory)
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('knowledge.schema_migrations') IS NOT NULL")
        row = cur.fetchone()
        done: set[str] = set()
        if row and row[0]:
            cur.execute("SELECT version FROM knowledge.schema_migrations")
            done = {r[0] for r in cur.fetchall()}
    for f in files:
        version = f.stem
        if version in done:
            continue
        with conn.transaction(), conn.cursor() as cur:
            for stmt in split_statements(f.read_text(encoding="utf-8")):
                cur.execute(stmt.encode())
            cur.execute("INSERT INTO knowledge.schema_migrations (version) VALUES (%s)", (version,))
        applied.append(version)
    return applied
