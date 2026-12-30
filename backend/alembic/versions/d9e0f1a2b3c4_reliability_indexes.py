"""Reliability indexes for bounded list, search and retention queries.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d9e0f1a2b3c4"
down_revision: Union[str, Sequence[str], None] = "c8d9e0f1a2b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEXES = [
    (
        "ix_workflow_runs_status_updated",
        "workflow_runs",
        ["status", "updated_at"],
        {},
    ),
    (
        "uq_workflow_pending_actions_run_step_pending",
        "workflow_pending_actions",
        ["workflow_run_id", "step_id"],
        {"unique": True, "postgresql_where": sa.text("status = 'pending'")},
    ),
    (
        "ix_workflow_pending_actions_status_expires",
        "workflow_pending_actions",
        ["status", "expires_at"],
        {},
    ),
    (
        "ix_user_memories_user_updated",
        "user_memories",
        ["user_id", sa.text("updated_at DESC")],
        {},
    ),
    (
        "ix_user_memories_expires_partial",
        "user_memories",
        ["expires_at"],
        {"postgresql_where": sa.text("expires_at IS NOT NULL")},
    ),
    (
        "ix_product_snapshots_user_created",
        "product_snapshots",
        ["user_id", sa.text("created_at DESC")],
        {},
    ),
    ("ix_product_snapshots_created", "product_snapshots", ["created_at"], {}),
    (
        "ix_price_observations_listing_status_captured",
        "price_observations",
        ["listing_id", "status", sa.text("captured_at DESC")],
        {},
    ),
    (
        "ix_price_observations_user_captured",
        "price_observations",
        ["user_id", sa.text("captured_at DESC")],
        {},
    ),
    (
        "ix_price_observations_captured_recorded",
        "price_observations",
        ["captured_at", "recorded_at"],
        {},
    ),
    (
        "ix_review_summaries_owner_created",
        "review_summaries",
        [sa.text("(summary ->> 'owner_id')"), sa.text("created_at DESC")],
        {},
    ),
    (
        "ix_review_summaries_listing_created",
        "review_summaries",
        ["listing_id", sa.text("created_at DESC")],
        {},
    ),
    (
        "ix_sessions_updated",
        "sessions",
        ["updated_at"],
        {},
    ),
    (
        "ix_messages_session_created",
        "messages",
        ["session_id", sa.text("created_at DESC")],
        {},
    ),
    ("ix_messages_created", "messages", ["created_at"], {}),
    (
        "ix_price_alerts_listing_status_target",
        "price_alerts",
        ["listing_id", "status", "target_price"],
        {},
    ),
    (
        "ix_alert_notifications_user_created",
        "alert_notifications",
        ["user_id", sa.text("created_at DESC")],
        {},
    ),
    (
        "ix_alert_notifications_created",
        "alert_notifications",
        ["created_at"],
        {},
    ),
    (
        "ix_rejected_products_context_created",
        "rejected_products",
        ["context_id", sa.text("created_at DESC")],
        {},
    ),
    (
        "ix_auth_tokens_expires_unrevoked",
        "auth_tokens",
        ["expires_at"],
        {"postgresql_where": sa.text("revoked_at IS NULL")},
    ),
]


def upgrade() -> None:
    # Purane duplicate pending commands hon to sabse naya rakho, baaki
    # imaandaari se expired karo — unique index lagne se pehle race ka
    # purana asar saaf ho, koi command chupchaap execute na ho.
    op.execute(
        """
        UPDATE workflow_pending_actions AS older
        SET status = 'expired', updated_at = NOW()
        WHERE older.status = 'pending'
          AND EXISTS (
              SELECT 1
              FROM workflow_pending_actions AS newer
              WHERE newer.workflow_run_id = older.workflow_run_id
                AND newer.step_id = older.step_id
                AND newer.status = 'pending'
                AND (
                    newer.created_at > older.created_at
                    OR (
                        newer.created_at = older.created_at
                        AND newer.id > older.id
                    )
                )
          )
        """
    )
    for name, table, columns, kwargs in INDEXES:
        op.create_index(name, table, columns, **kwargs)


def downgrade() -> None:
    for name, table, _columns, _kwargs in reversed(INDEXES):
        op.drop_index(name, table_name=table)
