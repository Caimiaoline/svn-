"""add grounded intent search feedback

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intent_feedback",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("query", sa.String(length=500), nullable=False),
        sa.Column("label", sa.String(length=32), nullable=False),
        sa.Column(
            "workspace_id",
            sa.Integer(),
            sa.ForeignKey("workspaces.id"),
            nullable=False,
        ),
        sa.Column("path", sa.String(length=2048), nullable=False),
        sa.Column("line", sa.Integer(), nullable=False),
        sa.Column("field", sa.String(length=500), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "query",
            "workspace_id",
            "path",
            "line",
            name="uq_intent_feedback_result",
        ),
    )
    op.create_index(
        "ix_intent_feedback_user_id", "intent_feedback", ["user_id"]
    )
    op.create_index(
        "ix_intent_feedback_workspace_id",
        "intent_feedback",
        ["workspace_id"],
    )
    op.create_index(
        "ix_intent_feedback_label", "intent_feedback", ["label"]
    )


def downgrade() -> None:
    op.drop_index("ix_intent_feedback_label", table_name="intent_feedback")
    op.drop_index("ix_intent_feedback_workspace_id", table_name="intent_feedback")
    op.drop_index("ix_intent_feedback_user_id", table_name="intent_feedback")
    op.drop_table("intent_feedback")
