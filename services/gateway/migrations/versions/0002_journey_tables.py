"""Journey tables: briefs, share links, resource ownership index, versions.

Revision ID: 0002_journey_tables
Revises: 0001_base_tables
Create Date: 2026-09-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_journey_tables"
down_revision = "0001_base_tables"
branch_labels = None
depends_on = None


def _project_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["project_id"], ["projects.id"], name=f"fk_{table}_project_id_projects", ondelete="CASCADE"
    )


def _org_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["org_id"], ["organisations.id"], name=f"fk_{table}_org_id_organisations"
    )


def _user_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["created_by"], ["users.id"], name=f"fk_{table}_created_by_users"
    )


def upgrade() -> None:
    op.create_table(
        "briefs",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("project_id", sa.String(26), nullable=False),
        sa.Column("org_id", sa.String(26), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("reference_sample_ids", sa.JSON(), nullable=False),
        sa.Column("user_limits", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        _user_fk("briefs"),
        _org_fk("briefs"),
        _project_fk("briefs"),
        sa.PrimaryKeyConstraint("id", name="pk_briefs"),
    )
    op.create_index("ix_briefs_project_id", "briefs", ["project_id"])
    op.create_index("ix_briefs_org_id", "briefs", ["org_id"])

    op.create_table(
        "share_links",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("project_id", sa.String(26), nullable=False),
        sa.Column("org_id", sa.String(26), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("permission", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "permission IN ('view', 'view_comment', 'view_export')",
            name="ck_share_links_permission",
        ),
        _user_fk("share_links"),
        _org_fk("share_links"),
        _project_fk("share_links"),
        sa.PrimaryKeyConstraint("id", name="pk_share_links"),
        sa.UniqueConstraint("token_hash", name="uq_share_links_token_hash"),
    )
    op.create_index("ix_share_links_project_id", "share_links", ["project_id"])
    op.create_index("ix_share_links_org_id", "share_links", ["org_id"])

    op.create_table(
        "project_resources",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("project_id", sa.String(26), nullable=True),
        sa.Column("org_id", sa.String(26), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_by", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('site', 'intent', 'variant', 'job', 'export', 'fingerprint')",
            name="ck_project_resources_kind",
        ),
        _user_fk("project_resources"),
        _org_fk("project_resources"),
        _project_fk("project_resources"),
        sa.PrimaryKeyConstraint("id", name="pk_project_resources"),
    )
    op.create_index("ix_project_resources_org_id", "project_resources", ["org_id"])
    op.create_index(
        "ix_project_resources_project_kind", "project_resources", ["project_id", "kind"]
    )

    op.create_table(
        "versions",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("project_id", sa.String(26), nullable=False),
        sa.Column("org_id", sa.String(26), nullable=False),
        sa.Column("label", sa.String(200), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        _user_fk("versions"),
        _org_fk("versions"),
        _project_fk("versions"),
        sa.PrimaryKeyConstraint("id", name="pk_versions"),
    )
    op.create_index("ix_versions_project_id", "versions", ["project_id"])
    op.create_index("ix_versions_org_id", "versions", ["org_id"])


def downgrade() -> None:
    for table, indexes in (
        ("versions", ["ix_versions_org_id", "ix_versions_project_id"]),
        ("project_resources", ["ix_project_resources_project_kind", "ix_project_resources_org_id"]),
        ("share_links", ["ix_share_links_org_id", "ix_share_links_project_id"]),
        ("briefs", ["ix_briefs_org_id", "ix_briefs_project_id"]),
    ):
        for index in indexes:
            op.drop_index(index, table_name=table)
        op.drop_table(table)
