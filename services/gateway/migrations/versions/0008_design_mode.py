"""Design mode per project (RFC-0018, constitution V scoped to Comply mode).

Adds ``projects.mode``: ``explore`` (statutory code packs are reported as a baseline, never
applied) or ``comply`` (the code binds). New projects start in Explore (the product default).
Projects that already exist are set to ``comply``: their designs were made with the code
binding, so their next generations behave exactly as before until the designer switches; no
existing design's compliance label changes (FR-003: each variant records its own mode).

Revision ID: 0008_design_mode
Revises: 0007_edit_feedback
Create Date: 2026-09-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_design_mode"
down_revision = "0007_edit_feedback"
branch_labels = None
depends_on = None

MODES = "mode IN ('explore', 'comply')"


def upgrade() -> None:
    # batch mode: SQLite cannot add a CHECK constraint to an existing table in place
    with op.batch_alter_table("projects") as batch:
        batch.add_column(
            sa.Column("mode", sa.String(16), nullable=False, server_default="comply")
        )
        batch.create_check_constraint("ck_projects_mode", MODES)
    # existing projects keep today's behaviour (comply); new ones default to explore
    with op.batch_alter_table("projects") as batch:
        batch.alter_column("mode", server_default="explore")


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_constraint("ck_projects_mode", type_="check")
        batch.drop_column("mode")
