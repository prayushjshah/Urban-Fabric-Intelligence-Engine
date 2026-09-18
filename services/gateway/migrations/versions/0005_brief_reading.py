"""Brief confidentiality and stored reading (RFC-0003, UPS 1.3.0).

Adds ``projects.confidentiality``, ``briefs.confidentiality`` (``standard`` | ``restricted``,
existing rows become ``standard``) and ``briefs.reading`` (the latest UPS ``BriefReading``).

Revision ID: 0005_brief_reading
Revises: 0004_org_capabilities
Create Date: 2026-09-18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_brief_reading"
down_revision = "0004_org_capabilities"
branch_labels = None
depends_on = None

LEVELS = "confidentiality IN ('standard', 'restricted')"


def _confidentiality() -> sa.Column[str]:
    return sa.Column("confidentiality", sa.String(16), server_default="standard", nullable=False)


def upgrade() -> None:
    # batch mode: SQLite cannot add a CHECK constraint to an existing table in place
    with op.batch_alter_table("projects") as batch:
        batch.add_column(_confidentiality())
        batch.create_check_constraint("ck_projects_confidentiality", LEVELS)
    with op.batch_alter_table("briefs") as batch:
        batch.add_column(_confidentiality())
        batch.add_column(sa.Column("reading", sa.JSON(), nullable=True))
        batch.create_check_constraint("ck_briefs_confidentiality", LEVELS)


def downgrade() -> None:
    with op.batch_alter_table("briefs") as batch:
        batch.drop_constraint("ck_briefs_confidentiality", type_="check")
        batch.drop_column("reading")
        batch.drop_column("confidentiality")
    with op.batch_alter_table("projects") as batch:
        batch.drop_constraint("ck_projects_confidentiality", type_="check")
        batch.drop_column("confidentiality")
