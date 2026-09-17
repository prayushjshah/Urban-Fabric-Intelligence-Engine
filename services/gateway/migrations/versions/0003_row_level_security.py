"""Row-level security by org_id (PostgreSQL only; skipped on SQLite dev databases).

The gateway sets ``pingala.org_ids`` (comma list) per transaction via ``set_config`` once the
caller is authenticated; rows of other organisations are invisible even if a query forgets its
``WHERE org_id`` filter. ``FORCE`` applies the policy to the table owner too.

Revision ID: 0003_row_level_security
Revises: 0002_journey_tables
Create Date: 2026-09-17
"""

from __future__ import annotations

from alembic import op

revision = "0003_row_level_security"
down_revision = "0002_journey_tables"
branch_labels = None
depends_on = None

TENANT_TABLES = ("projects", "briefs", "share_links", "project_resources", "versions")
POLICY = "tenant_isolation"
PREDICATE = (
    "org_id = ANY (string_to_array(coalesce(current_setting('pingala.org_ids', true), ''), ','))"
)


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {POLICY} ON {table} USING ({PREDICATE}) WITH CHECK ({PREDICATE})"
        )


def downgrade() -> None:
    if not _is_postgres():
        return
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {POLICY} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
