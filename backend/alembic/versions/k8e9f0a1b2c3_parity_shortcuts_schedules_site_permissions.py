"""Parity: saved shortcuts + scheduled browser tasks + site rules.

alert_notifications ka kind ab 'scheduled_task' bhi rakhta hai
(samay par chale kaam ki result notification, dedupe_key se ek
due pal ki ek hi notification).

Downgrade: scheduled_task notification rows pehle mit ti hain,
phir purana kind constraint wapas. Teen nayi table mit jati hain
— disposable ke bahar pehle export le lo.

Revision ID: k8e9f0a1b2c3
Revises: j7d8e9f1a2b3
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "k8e9f0a1b2c3"
down_revision: Union[str, Sequence[str], None] = "j7d8e9f1a2b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SKILL_CK = (
    "skill IN ('shopping','email','doctor','reminder','bill',"
    "'travel','emergency','general','social')"
)
_DANGEROUS_CK = (
    "dangerous_action IS NULL OR dangerous_action IN "
    "('add_to_cart','purchase','send_email','book_appointment',"
    "'delete','create_reminder','create_bill','mark_bill_paid',"
    "'create_travel_plan')"
)


def upgrade() -> None:
    op.create_table(
        "saved_shortcuts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("trigger_phrase", sa.String(length=200), nullable=False),
        sa.Column(
            "normalized_trigger", sa.String(length=200), nullable=False
        ),
        sa.Column("goal", sa.String(length=500), nullable=False),
        sa.Column("skill", sa.String(length=30), nullable=False),
        sa.Column("intent", sa.String(length=60), nullable=False),
        sa.Column("dangerous_action", sa.String(length=40), nullable=True),
        sa.Column("steps_json", sa.Text(), nullable=True),
        sa.Column("has_dangerous_step", sa.Boolean(), nullable=False),
        sa.Column(
            "source_workflow_run_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("run_count", sa.Integer(), nullable=False),
        sa.Column(
            "last_run_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(_SKILL_CK, name="ck_saved_shortcuts_skill"),
        sa.CheckConstraint(
            _DANGEROUS_CK, name="ck_saved_shortcuts_dangerous"
        ),
        sa.CheckConstraint(
            "run_count >= 0", name="ck_saved_shortcuts_run_count"
        ),
        sa.ForeignKeyConstraint(
            ["source_workflow_run_id"],
            ["workflow_runs.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_saved_shortcuts_user_id"), "saved_shortcuts", ["user_id"]
    )
    op.create_index(
        "uq_saved_shortcuts_user_trigger",
        "saved_shortcuts",
        ["user_id", "normalized_trigger"],
        unique=True,
    )
    op.create_index(
        "ix_saved_shortcuts_user_created",
        "saved_shortcuts",
        ["user_id", "created_at"],
    )
    op.create_table(
        "scheduled_browser_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("goal", sa.String(length=500), nullable=False),
        sa.Column("skill", sa.String(length=30), nullable=False),
        sa.Column("intent", sa.String(length=60), nullable=False),
        sa.Column("dangerous_action", sa.String(length=40), nullable=True),
        sa.Column("steps_json", sa.Text(), nullable=True),
        sa.Column("has_dangerous_step", sa.Boolean(), nullable=False),
        sa.Column(
            "shortcut_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("recurrence", sa.String(length=20), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "next_run_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("timezone_name", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "last_claimed_for", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "last_run_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "last_workflow_run_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("last_result", sa.String(length=60), nullable=True),
        sa.Column("run_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(_SKILL_CK, name="ck_scheduled_tasks_skill"),
        sa.CheckConstraint(
            _DANGEROUS_CK, name="ck_scheduled_tasks_dangerous"
        ),
        sa.CheckConstraint(
            "recurrence IN ('none','daily','weekly')",
            name="ck_scheduled_tasks_recurrence",
        ),
        sa.CheckConstraint(
            "status IN ('active','paused','done','cancelled')",
            name="ck_scheduled_tasks_status",
        ),
        sa.CheckConstraint(
            "status <> 'active' OR next_run_at IS NOT NULL",
            name="ck_scheduled_tasks_active_next",
        ),
        sa.CheckConstraint(
            "timezone_name = 'Asia/Kolkata'",
            name="ck_scheduled_tasks_timezone",
        ),
        sa.CheckConstraint(
            "run_count >= 0", name="ck_scheduled_tasks_run_count"
        ),
        sa.ForeignKeyConstraint(
            ["last_workflow_run_id"],
            ["workflow_runs.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["shortcut_id"], ["saved_shortcuts.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_scheduled_browser_tasks_user_id"),
        "scheduled_browser_tasks",
        ["user_id"],
    )
    op.create_index(
        "ix_scheduled_tasks_user_status_next",
        "scheduled_browser_tasks",
        ["user_id", "status", "next_run_at"],
    )
    op.create_index(
        "ix_scheduled_tasks_due",
        "scheduled_browser_tasks",
        ["status", "next_run_at"],
    )
    op.create_table(
        "site_permission_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("permission", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(
            "permission IN ('allow','block','confirm')",
            name="ck_site_permission_rules_permission",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_site_permission_rules_user_id"),
        "site_permission_rules",
        ["user_id"],
    )
    op.create_index(
        "uq_site_permission_rules_user_host",
        "site_permission_rules",
        ["user_id", "host"],
        unique=True,
    )
    op.create_index(
        "ix_site_permission_rules_user",
        "site_permission_rules",
        ["user_id", "permission"],
    )
    op.drop_constraint(
        "ck_alert_notifications_kind", "alert_notifications", type_="check"
    )
    op.create_check_constraint(
        "ck_alert_notifications_kind",
        "alert_notifications",
        "kind IN ('price_alert','reminder','bill_due','scheduled_task')",
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM alert_notifications WHERE kind = 'scheduled_task'"
    )
    op.drop_constraint(
        "ck_alert_notifications_kind", "alert_notifications", type_="check"
    )
    op.create_check_constraint(
        "ck_alert_notifications_kind",
        "alert_notifications",
        "kind IN ('price_alert','reminder','bill_due')",
    )
    op.drop_index(
        "ix_site_permission_rules_user", table_name="site_permission_rules"
    )
    op.drop_index(
        "uq_site_permission_rules_user_host",
        table_name="site_permission_rules",
    )
    op.drop_index(
        op.f("ix_site_permission_rules_user_id"),
        table_name="site_permission_rules",
    )
    op.drop_table("site_permission_rules")
    op.drop_index(
        "ix_scheduled_tasks_due", table_name="scheduled_browser_tasks"
    )
    op.drop_index(
        "ix_scheduled_tasks_user_status_next",
        table_name="scheduled_browser_tasks",
    )
    op.drop_index(
        op.f("ix_scheduled_browser_tasks_user_id"),
        table_name="scheduled_browser_tasks",
    )
    op.drop_table("scheduled_browser_tasks")
    op.drop_index(
        "ix_saved_shortcuts_user_created", table_name="saved_shortcuts"
    )
    op.drop_index(
        "uq_saved_shortcuts_user_trigger", table_name="saved_shortcuts"
    )
    op.drop_index(
        op.f("ix_saved_shortcuts_user_id"), table_name="saved_shortcuts"
    )
    op.drop_table("saved_shortcuts")
