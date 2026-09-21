"""Chat-edit follow-up loop and feedback pool.

Adds ``edit_turns`` (org-scoped operational state: the intent edited, the question and the
pre-validated options offered, the chosen option, the intent made; deleted with the project; row
level security on PostgreSQL like the other tenant tables) and ``edit_feedback`` (the anonymised,
cross-organisation training pool: salted hashes instead of ids, no free text for restricted
projects).

``organisations.training_opt_in`` becomes the per-organisation opt-out of that pool (constitution
VIII 2.1.2, owner decision 2026-09-21): pooling is on by default, so the column gets a server
default of true and every existing organisation is set to true; an organisation opts out by
setting it false. Downgrade restores the old default (false) and leaves the values as they are.
Client uploads are never used for training without explicit opt-in (unchanged).

Revision ID: 0007_edit_feedback
Revises: 0006_project_resume
Create Date: 2026-09-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_edit_feedback"
down_revision = "0006_project_resume"
branch_labels = None
depends_on = None

POLICY = "tenant_isolation"
PREDICATE = (
    "org_id = ANY (string_to_array(coalesce(current_setting('pingala.org_ids', true), ''), ','))"
)


def upgrade() -> None:
    with op.batch_alter_table("organisations") as batch:
        batch.alter_column("training_opt_in", existing_type=sa.Boolean(), server_default=sa.true())
    op.execute(sa.text("UPDATE organisations SET training_opt_in = :on").bindparams(on=True))
    op.create_table(
        "edit_turns",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("org_id", sa.String(26), nullable=False),
        sa.Column("project_id", sa.String(26), nullable=False),
        sa.Column("intent_id", sa.String(64), nullable=False),
        sa.Column("child_intent_id", sa.String(64), nullable=True),
        sa.Column("request", sa.Text(), nullable=True),
        sa.Column("question", sa.Text(), nullable=True),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("chosen_option_id", sa.String(32), nullable=True),
        sa.Column("interpreted", sa.Boolean(), nullable=False),
        sa.Column("feedback_id", sa.String(26), nullable=True),
        sa.Column("created_by", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organisations.id"], name="fk_edit_turns_org_id_organisations"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_edit_turns_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_edit_turns_created_by_users"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_edit_turns"),
    )
    op.create_index("ix_edit_turns_org_id", "edit_turns", ["org_id"])
    op.create_index("ix_edit_turns_project_id", "edit_turns", ["project_id"])

    op.create_table(
        "edit_feedback",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_ref", sa.String(64), nullable=False),
        sa.Column("project_ref", sa.String(64), nullable=False),
        sa.Column("user_ref", sa.String(64), nullable=False),
        sa.Column("restricted", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("text_ref", sa.String(64), nullable=False),
        sa.Column("ambiguity_class", sa.String(32), nullable=False),
        sa.Column("catalogue_digest", sa.String(32), nullable=True),
        sa.Column("reader", sa.String(128), nullable=False),
        sa.Column("interpreted", sa.Boolean(), nullable=False),
        sa.Column("follow_up_of", sa.String(26), nullable=True),
        sa.Column("question", sa.Text(), nullable=True),
        sa.Column("options_shown", sa.Boolean(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("chosen_option_id", sa.String(32), nullable=True),
        sa.Column("custom_answer", sa.Text(), nullable=True),
        sa.Column("applied_patch", sa.JSON(), nullable=True),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("rating", sa.String(8), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "outcome IN ('pending', 'kept', 'undone', 'none')", name="ck_edit_feedback_outcome"
        ),
        sa.CheckConstraint(
            "rating IS NULL OR rating IN ('up', 'down')", name="ck_edit_feedback_rating"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_edit_feedback"),
    )
    op.create_index("ix_edit_feedback_project_ref", "edit_feedback", ["project_ref"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE edit_turns ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE edit_turns FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {POLICY} ON edit_turns USING ({PREDICATE}) WITH CHECK ({PREDICATE})"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS {POLICY} ON edit_turns")
    op.drop_index("ix_edit_feedback_project_ref", table_name="edit_feedback")
    op.drop_table("edit_feedback")
    op.drop_index("ix_edit_turns_project_id", table_name="edit_turns")
    op.drop_index("ix_edit_turns_org_id", table_name="edit_turns")
    op.drop_table("edit_turns")
    with op.batch_alter_table("organisations") as batch:
        batch.alter_column("training_opt_in", existing_type=sa.Boolean(), server_default=None)
