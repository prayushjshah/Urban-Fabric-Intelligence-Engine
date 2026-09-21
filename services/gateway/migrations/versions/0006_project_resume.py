"""Where the designer left each project (T043): resume from the server.

Adds ``projects.current_step`` (a journey step or NULL), ``projects.current_intent_id``,
``projects.current_variant_id`` (the working design) and ``projects.state_updated_at``. Existing
projects keep NULLs: the resume endpoint then derives the step from the project's records.

Revision ID: 0006_project_resume
Revises: 0005_brief_reading
Create Date: 2026-09-18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_project_resume"
down_revision = "0005_brief_reading"
branch_labels = None
depends_on = None

STEPS = (
    "current_step IS NULL OR current_step IN ('describe', 'review', 'generate', 'refine', 'export')"
)


def upgrade() -> None:
    # batch mode: SQLite cannot add a CHECK constraint to an existing table in place
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("current_step", sa.String(16), nullable=True))
        batch.add_column(sa.Column("current_intent_id", sa.String(64), nullable=True))
        batch.add_column(sa.Column("current_variant_id", sa.String(64), nullable=True))
        batch.add_column(sa.Column("state_updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_check_constraint("ck_projects_current_step", STEPS)


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_constraint("ck_projects_current_step", type_="check")
        batch.drop_column("state_updated_at")
        batch.drop_column("current_variant_id")
        batch.drop_column("current_intent_id")
        batch.drop_column("current_step")
