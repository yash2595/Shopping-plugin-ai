"""Privacy: append-only consent event record.

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c8d9e0f1a2b3"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consent_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("consent_type", sa.String(length=50), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("previous_enabled", sa.Boolean(), nullable=False),
        sa.Column("new_enabled", sa.Boolean(), nullable=False),
        sa.Column("delete_existing", sa.Boolean(), nullable=False),
        sa.Column("deleted_count", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("policy_version", sa.String(length=50), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "consent_type IN ('memory', 'cloud_processing', 'page_capture')",
            name="ck_consent_events_type",
        ),
        sa.CheckConstraint(
            "action IN ('granted', 'revoked')",
            name="ck_consent_events_action",
        ),
        sa.CheckConstraint(
            "deleted_count IS NULL OR deleted_count >= 0",
            name="ck_consent_events_deleted_count",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_consent_events_user_id",
        "consent_events",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_consent_events_user_created",
        "consent_events",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_consent_events_user_type_created",
        "consent_events",
        ["user_id", "consent_type", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_consent_events_user_type_created", table_name="consent_events")
    op.drop_index("ix_consent_events_user_created", table_name="consent_events")
    op.drop_index("ix_consent_events_user_id", table_name="consent_events")
    op.drop_table("consent_events")
