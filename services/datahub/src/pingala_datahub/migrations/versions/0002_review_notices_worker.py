"""Review, notices and background worker additions (T041-T052).

- ``collection_requests``: ``heartbeat_at`` (stale running requests resume after a restart),
  ``not_before`` and ``attempts`` (backoff when a source is busy).
- ``data_notices``: ``site_id``, ``area_id`` and ``event_key`` (one notice per project per event).
- ``hub_state``: lane pause switches and project data usage (small key/value rows).

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-17 21:10:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("collection_requests", schema=None) as batch_op:
        batch_op.add_column(sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("not_before", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0")
        )

    with op.batch_alter_table("data_notices", schema=None) as batch_op:
        batch_op.add_column(sa.Column("site_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("area_id", sa.String(length=26), nullable=True))
        batch_op.add_column(sa.Column("event_key", sa.String(length=120), nullable=True))
        batch_op.create_unique_constraint(
            "uq_data_notices_project_event", ["project_id", "event_key"]
        )

    op.create_table(
        "hub_state",
        sa.Column("key", sa.String(length=160), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_hub_state")),
    )


def downgrade() -> None:
    op.drop_table("hub_state")
    with op.batch_alter_table("data_notices", schema=None) as batch_op:
        batch_op.drop_constraint("uq_data_notices_project_event", type_="unique")
        batch_op.drop_column("event_key")
        batch_op.drop_column("area_id")
        batch_op.drop_column("site_id")
    with op.batch_alter_table("collection_requests", schema=None) as batch_op:
        batch_op.drop_column("attempts")
        batch_op.drop_column("not_before")
        batch_op.drop_column("heartbeat_at")
