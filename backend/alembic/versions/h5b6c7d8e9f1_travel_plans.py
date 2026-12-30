"""Travel plans: yatra slots, capture options, booking gate.

travel_plans owner-scoped hai (user CASCADE). Options JSONB array
bounded hai (adhiktam 30, check constraint). reminder_id/bill_id
asal Reminder/Bill ki taraf SET NULL FK hain. Booking gate ke liye
sirf confirm token ka hash + expiry hai — asal token kabhi store
nahi hota, aur asal booking/payment is schema se hota hi nahi.

Downgrade: travel_plans table mit jati hai (reminder/bill rows
bachi rehti hain, woh user ke apne record hain) — disposable ke
bahar pehle export le lo.

Revision ID: h5b6c7d8e9f1
Revises: g4a5b6c7d8e9
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "h5b6c7d8e9f1"
down_revision: Union[str, Sequence[str], None] = "g4a5b6c7d8e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "travel_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("origin", sa.String(length=120), nullable=True),
        sa.Column("destination", sa.String(length=120), nullable=False),
        sa.Column("travel_date", sa.Date(), nullable=False),
        sa.Column("return_date", sa.Date(), nullable=True),
        sa.Column("travellers", sa.Integer(), nullable=False),
        sa.Column("nights", sa.Integer(), nullable=True),
        sa.Column("budget_inr", sa.Numeric(12, 2), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "options", postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "selected_option",
            postgresql.JSONB(astext_type=sa.Text(), none_as_null=True),
            nullable=True,
        ),
        sa.Column(
            "reminder_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column(
            "bill_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("confirm_token_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "confirm_expires_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(
            "mode IN ('train','flight','hotel')",
            name="ck_travel_plans_mode",
        ),
        sa.CheckConstraint(
            "status IN ('draft','options_ready','selected','cancelled')",
            name="ck_travel_plans_status",
        ),
        sa.CheckConstraint(
            "travellers >= 1 AND travellers <= 20",
            name="ck_travel_plans_travellers",
        ),
        sa.CheckConstraint(
            "nights IS NULL OR (nights >= 1 AND nights <= 60)",
            name="ck_travel_plans_nights",
        ),
        sa.CheckConstraint(
            "budget_inr IS NULL OR budget_inr > 0",
            name="ck_travel_plans_budget_positive",
        ),
        sa.CheckConstraint(
            "return_date IS NULL OR return_date >= travel_date",
            name="ck_travel_plans_return_after_travel",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(options) = 'array' "
            "AND jsonb_array_length(options) <= 30",
            name="ck_travel_plans_options_bounded",
        ),
        sa.CheckConstraint(
            "selected_option IS NULL "
            "OR jsonb_typeof(selected_option) = 'object'",
            name="ck_travel_plans_selected_object",
        ),
        sa.CheckConstraint(
            "(confirm_token_hash IS NULL AND confirm_expires_at IS NULL) "
            "OR (confirm_token_hash IS NOT NULL "
            "AND confirm_expires_at IS NOT NULL "
            "AND char_length(confirm_token_hash) = 64)",
            name="ck_travel_plans_confirm_gate_shape",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["reminder_id"], ["reminders.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["bills.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_travel_plans_user_id"), "travel_plans", ["user_id"]
    )
    op.create_index(
        op.f("ix_travel_plans_reminder_id"),
        "travel_plans",
        ["reminder_id"],
    )
    op.create_index(
        op.f("ix_travel_plans_bill_id"), "travel_plans", ["bill_id"]
    )
    op.create_index(
        "ix_travel_plans_user_status_date",
        "travel_plans",
        ["user_id", "status", "travel_date"],
    )
    op.create_index(
        "ix_travel_plans_travel_date", "travel_plans", ["travel_date"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_travel_plans_travel_date", table_name="travel_plans"
    )
    op.drop_index(
        "ix_travel_plans_user_status_date", table_name="travel_plans"
    )
    op.drop_index(
        op.f("ix_travel_plans_bill_id"), table_name="travel_plans"
    )
    op.drop_index(
        op.f("ix_travel_plans_reminder_id"), table_name="travel_plans"
    )
    op.drop_index(
        op.f("ix_travel_plans_user_id"), table_name="travel_plans"
    )
    op.drop_table("travel_plans")
