"""Integrations: email drafts/attempts, appointment requests/booking
attempts, audit events. Idempotency unique (user_id, idempotency_key).

Revision ID: f2a3b4c5d6e7
Revises: d9e0f1a2b3c4
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, Sequence[str], None] = "d9e0f1a2b3c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _uuid():
    return postgresql.UUID(as_uuid=True)


def _ts():
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "email_drafts",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("recipient_email", sa.String(254), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("confirm_token_hash", sa.String(64), nullable=True),
        sa.Column("confirm_content_hash", sa.String(64), nullable=True),
        sa.Column("confirm_expires_at", _ts(), nullable=True),
        sa.Column("sent_at", _ts(), nullable=True),
        sa.Column("created_at", _ts(), nullable=False),
        sa.Column("updated_at", _ts(), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft','sent')", name="ck_email_drafts_status"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_email_drafts_user_id", "email_drafts", ["user_id"]
    )
    op.create_index(
        "ix_email_drafts_user_created",
        "email_drafts",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_email_drafts_created", "email_drafts", ["created_at"]
    )

    op.create_table(
        "email_send_attempts",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("draft_id", _uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("provider_message_id", sa.String(255), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("confirmed_via", sa.String(30), nullable=False),
        sa.Column("created_at", _ts(), nullable=False),
        sa.Column("updated_at", _ts(), nullable=False),
        sa.CheckConstraint(
            "status IN ('sending','sent','failed','not_configured')",
            name="ck_email_send_attempts_status",
        ),
        sa.CheckConstraint(
            "provider IN ('none','smtp','http')",
            name="ck_email_send_attempts_provider",
        ),
        sa.ForeignKeyConstraint(
            ["draft_id"], ["email_drafts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name="uq_email_send_attempts_user_key"
        ),
    )
    op.create_index(
        "ix_email_send_attempts_user_id", "email_send_attempts", ["user_id"]
    )
    op.create_index(
        "ix_email_send_attempts_draft_id", "email_send_attempts", ["draft_id"]
    )
    op.create_index(
        "ix_email_send_attempts_user_created",
        "email_send_attempts",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_email_send_attempts_created", "email_send_attempts", ["created_at"]
    )

    op.create_table(
        "appointment_requests",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("provider_name", sa.String(200), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("preferred_start", _ts(), nullable=True),
        sa.Column("preferred_end", _ts(), nullable=True),
        sa.Column("contact_phone", sa.String(32), nullable=True),
        sa.Column("clinic_phone", sa.String(32), nullable=True),
        sa.Column("notes", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("confirm_token_hash", sa.String(64), nullable=True),
        sa.Column("confirm_content_hash", sa.String(64), nullable=True),
        sa.Column("confirm_expires_at", _ts(), nullable=True),
        sa.Column("confirmation_id", sa.String(255), nullable=True),
        sa.Column("slot_start", _ts(), nullable=True),
        sa.Column("slot_end", _ts(), nullable=True),
        sa.Column("booked_at", _ts(), nullable=True),
        sa.Column("created_at", _ts(), nullable=False),
        sa.Column("updated_at", _ts(), nullable=False),
        sa.CheckConstraint(
            "status IN ('requested','booked')",
            name="ck_appointment_requests_status",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_appointment_requests_user_id", "appointment_requests", ["user_id"]
    )
    op.create_index(
        "ix_appointment_requests_user_created",
        "appointment_requests",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_appointment_requests_created",
        "appointment_requests",
        ["created_at"],
    )

    op.create_table(
        "booking_attempts",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("appointment_request_id", _uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("confirmation_id", sa.String(255), nullable=True),
        sa.Column("slot_start", _ts(), nullable=True),
        sa.Column("slot_end", _ts(), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("confirmed_via", sa.String(30), nullable=False),
        sa.Column("created_at", _ts(), nullable=False),
        sa.Column("updated_at", _ts(), nullable=False),
        sa.CheckConstraint(
            "status IN ('booking','booked','failed','not_configured')",
            name="ck_booking_attempts_status",
        ),
        sa.CheckConstraint(
            "provider IN ('none','http')", name="ck_booking_attempts_provider"
        ),
        sa.ForeignKeyConstraint(
            ["appointment_request_id"],
            ["appointment_requests.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name="uq_booking_attempts_user_key"
        ),
    )
    op.create_index(
        "ix_booking_attempts_user_id", "booking_attempts", ["user_id"]
    )
    op.create_index(
        "ix_booking_attempts_appointment_request_id",
        "booking_attempts",
        ["appointment_request_id"],
    )
    op.create_index(
        "ix_booking_attempts_user_created",
        "booking_attempts",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_booking_attempts_created", "booking_attempts", ["created_at"]
    )

    op.create_table(
        "integration_audit_events",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("target_id", _uuid(), nullable=True),
        sa.Column("recipient_masked", sa.String(254), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("content_length", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("provider_message_id", sa.String(255), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("confirmed_via", sa.String(30), nullable=False),
        sa.Column("created_at", _ts(), nullable=False),
        sa.CheckConstraint(
            "action IN ('email_send','appointment_book')",
            name="ck_integration_audit_events_action",
        ),
        sa.CheckConstraint(
            "outcome IN ('sent','booked','failed','not_configured')",
            name="ck_integration_audit_events_outcome",
        ),
        sa.CheckConstraint(
            "content_length >= 0", name="ck_integration_audit_events_length"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_integration_audit_events_user_id",
        "integration_audit_events",
        ["user_id"],
    )
    op.create_index(
        "ix_integration_audit_events_user_created",
        "integration_audit_events",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_integration_audit_events_created",
        "integration_audit_events",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_table("integration_audit_events")
    op.drop_table("booking_attempts")
    op.drop_table("appointment_requests")
    op.drop_table("email_send_attempts")
    op.drop_table("email_drafts")
