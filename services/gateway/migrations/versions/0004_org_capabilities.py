"""Organisation capabilities for the validation window: validator, senior_validator, data_admin.

Revision ID: 0004_org_capabilities
Revises: 0003_row_level_security
Create Date: 2026-09-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_org_capabilities"
down_revision = "0003_row_level_security"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "org_capabilities",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("org_id", sa.String(26), nullable=False),
        sa.Column("user_id", sa.String(26), nullable=False),
        sa.Column("capability", sa.String(32), nullable=False),
        sa.Column("granted_by", sa.String(26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "capability IN ('validator', 'senior_validator', 'data_admin')",
            name="ck_org_capabilities_capability",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organisations.id"],
            name="fk_org_capabilities_org_id_organisations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_org_capabilities_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["granted_by"], ["users.id"], name="fk_org_capabilities_granted_by_users"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_org_capabilities"),
        sa.UniqueConstraint("org_id", "user_id", "capability", name="uq_org_capabilities_grant"),
    )
    op.create_index("ix_org_capabilities_org_id", "org_capabilities", ["org_id"])
    op.create_index("ix_org_capabilities_user_id", "org_capabilities", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_org_capabilities_user_id", table_name="org_capabilities")
    op.drop_index("ix_org_capabilities_org_id", table_name="org_capabilities")
    op.drop_table("org_capabilities")
