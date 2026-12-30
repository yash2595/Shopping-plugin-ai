"""Orchestration workflow runs: owner-scoped persisted checkpoint state.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_key", sa.String(length=64), nullable=False),
        sa.Column("skill", sa.String(length=30), nullable=False),
        sa.Column("intent", sa.String(length=60), nullable=False),
        sa.Column("goal", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("pause_code", sa.String(length=60), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending','running','waiting_confirmation','paused',"
            "'done','failed','cancelled')",
            name="ck_workflow_runs_status",
        ),
        sa.CheckConstraint("version >= 0", name="ck_workflow_runs_version"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_workflow_runs_user_id", "workflow_runs", ["user_id"], unique=False
    )
    op.create_index(
        "ix_workflow_runs_user_status",
        "workflow_runs",
        ["user_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_runs_user_created",
        "workflow_runs",
        ["user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_runs_user_created", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_user_status", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_user_id", table_name="workflow_runs")
    op.drop_table("workflow_runs")
