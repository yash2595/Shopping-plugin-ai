"""Workflow tool flow: tool context + frontend pending-action commands.

Revision ID: b7c8d9e0f1a2
Revises: d4e5f6a7b8c9
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b7c8d9e0f1a2"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_tool_contexts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("context_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_workflow_tool_contexts_workflow_run_id",
        "workflow_tool_contexts",
        ["workflow_run_id"],
        unique=True,
    )
    op.create_index(
        "ix_workflow_tool_contexts_user_id",
        "workflow_tool_contexts",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_tool_contexts_user",
        "workflow_tool_contexts",
        ["user_id"],
        unique=False,
    )
    op.create_table(
        "workflow_pending_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_id", sa.String(length=100), nullable=False),
        sa.Column("tool", sa.String(length=60), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("command_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("detail", sa.String(length=500), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending','reported','failed','expired','cancelled')",
            name="ck_workflow_pending_actions_status",
        ),
        sa.CheckConstraint(
            "tool IN ('open_offer','scroll_to_reviews','capture_reviews','doctor_search')",
            name="ck_workflow_pending_actions_tool",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_workflow_pending_actions_workflow_run_id",
        "workflow_pending_actions",
        ["workflow_run_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_pending_actions_user_id",
        "workflow_pending_actions",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_pending_actions_run_status",
        "workflow_pending_actions",
        ["workflow_run_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_pending_actions_user",
        "workflow_pending_actions",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workflow_pending_actions_user", table_name="workflow_pending_actions"
    )
    op.drop_index(
        "ix_workflow_pending_actions_run_status",
        table_name="workflow_pending_actions",
    )
    op.drop_index(
        "ix_workflow_pending_actions_user_id", table_name="workflow_pending_actions"
    )
    op.drop_index(
        "ix_workflow_pending_actions_workflow_run_id",
        table_name="workflow_pending_actions",
    )
    op.drop_table("workflow_pending_actions")
    op.drop_index(
        "ix_workflow_tool_contexts_user", table_name="workflow_tool_contexts"
    )
    op.drop_index(
        "ix_workflow_tool_contexts_user_id", table_name="workflow_tool_contexts"
    )
    op.drop_index(
        "ix_workflow_tool_contexts_workflow_run_id",
        table_name="workflow_tool_contexts",
    )
    op.drop_table("workflow_tool_contexts")
