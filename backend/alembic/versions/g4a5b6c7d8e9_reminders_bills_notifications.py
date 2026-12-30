"""Calendar: reminders + bills, notification generalize.

alert_notifications ab price alert ke saath reminder/bill-due
notification bhi rakhta hai: alert_id/arm_count nullable, kind/
title/body/source_id/dedupe_key naye. Dedupe partial unique index
ek due pal/cycle ki do notification rokta hai.

Downgrade: reminder/bill notification rows pehle mit ti hain
(price alert wali rehti hain), phir purana shape wapas. Reminders/
bills table mit jati hai — disposable ke bahar pehle export le lo.

Revision ID: g4a5b6c7d8e9
Revises: f3a4b5c6d7e8
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "g4a5b6c7d8e9"
down_revision: Union[str, Sequence[str], None] = "f3a4b5c6d7e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "reminders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recurrence", sa.String(length=20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "next_remind_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "last_notified_for", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(
            "recurrence IN ('none','daily','weekly','monthly')",
            name="ck_reminders_recurrence",
        ),
        sa.CheckConstraint(
            "status IN ('active','done','cancelled')",
            name="ck_reminders_status",
        ),
        sa.CheckConstraint(
            "status <> 'active' OR next_remind_at IS NOT NULL",
            name="ck_reminders_active_next",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_reminders_user_id"), "reminders", ["user_id"]
    )
    op.create_index(
        "ix_reminders_user_status_next",
        "reminders",
        ["user_id", "status", "next_remind_at"],
    )
    op.create_index(
        "ix_reminders_due", "reminders", ["status", "next_remind_at"]
    )
    op.create_table(
        "bills",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("amount_inr", sa.Numeric(12, 2), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("recurrence", sa.String(length=20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("anchor_day", sa.Integer(), nullable=True),
        sa.Column("last_notified_due_date", sa.Date(), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('bill','recharge')", name="ck_bills_kind"
        ),
        sa.CheckConstraint(
            "recurrence IN ('none','monthly','weekly')",
            name="ck_bills_recurrence",
        ),
        sa.CheckConstraint(
            "status IN ('pending','paid')", name="ck_bills_status"
        ),
        sa.CheckConstraint(
            "amount_inr IS NULL OR amount_inr > 0",
            name="ck_bills_amount_positive",
        ),
        sa.CheckConstraint(
            "anchor_day IS NULL OR (anchor_day >= 1 AND anchor_day <= 31)",
            name="ck_bills_anchor_day",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_bills_user_id"), "bills", ["user_id"])
    op.create_index(
        "ix_bills_user_status_due",
        "bills",
        ["user_id", "status", "due_date"],
    )
    op.create_index("ix_bills_due", "bills", ["status", "due_date"])

    # Notification generalize: purani price-alert rows kind ke
    # server_default se 'price_alert' ho jati hain.
    op.add_column(
        "alert_notifications",
        sa.Column(
            "kind",
            sa.String(length=30),
            server_default="price_alert",
            nullable=False,
        ),
    )
    op.add_column(
        "alert_notifications",
        sa.Column("title", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "alert_notifications",
        sa.Column("body", sa.String(length=1000), nullable=True),
    )
    op.add_column(
        "alert_notifications",
        sa.Column(
            "source_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.add_column(
        "alert_notifications",
        sa.Column("dedupe_key", sa.String(length=200), nullable=True),
    )
    op.alter_column(
        "alert_notifications", "alert_id", nullable=True
    )
    op.alter_column(
        "alert_notifications", "arm_count", nullable=True
    )
    op.create_check_constraint(
        "ck_alert_notifications_kind",
        "alert_notifications",
        "kind IN ('price_alert','reminder','bill_due')",
    )
    op.create_check_constraint(
        "ck_alert_notifications_price_alert_shape",
        "alert_notifications",
        "(kind = 'price_alert' AND alert_id IS NOT NULL "
        "AND arm_count IS NOT NULL) OR kind <> 'price_alert'",
    )
    # Feedback route me reminder/bill bhi aa sakta hai.
    op.drop_constraint("ck_feedback_route", "feedback", type_="check")
    op.create_check_constraint(
        "ck_feedback_route",
        "feedback",
        "route IS NULL OR route IN ('shopping', 'email', 'doctor', "
        "'reminder', 'bill', 'emergency', 'general')",
    )
    op.create_index(
        "uq_alert_notifications_dedupe_key",
        "alert_notifications",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text("dedupe_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute(
        "UPDATE feedback SET route = NULL "
        "WHERE route IN ('reminder', 'bill')"
    )
    op.drop_constraint("ck_feedback_route", "feedback", type_="check")
    op.create_check_constraint(
        "ck_feedback_route",
        "feedback",
        "route IS NULL OR route IN ('shopping', 'email', 'doctor', "
        "'emergency', 'general')",
    )
    op.drop_index(
        "uq_alert_notifications_dedupe_key",
        table_name="alert_notifications",
    )
    op.drop_constraint(
        "ck_alert_notifications_price_alert_shape",
        "alert_notifications",
        type_="check",
    )
    op.drop_constraint(
        "ck_alert_notifications_kind",
        "alert_notifications",
        type_="check",
    )
    # Reminder/bill notification purane shape me ja hi nahi sakti
    # (alert_id null hai); woh mit ti hain, price alert wali rehti hain.
    op.execute(
        "DELETE FROM alert_notifications WHERE kind <> 'price_alert'"
    )
    op.alter_column(
        "alert_notifications", "arm_count", nullable=False
    )
    op.alter_column(
        "alert_notifications", "alert_id", nullable=False
    )
    op.drop_column("alert_notifications", "dedupe_key")
    op.drop_column("alert_notifications", "source_id")
    op.drop_column("alert_notifications", "body")
    op.drop_column("alert_notifications", "title")
    op.drop_column("alert_notifications", "kind")
    op.drop_table("bills")
    op.drop_table("reminders")
