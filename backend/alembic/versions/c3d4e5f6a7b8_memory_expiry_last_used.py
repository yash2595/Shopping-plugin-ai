"""Memory retention: expires_at + last_used_at columns.

Revision ID: c3d4e5f6a7b8
Revises: f1a2b3c4d5e6
"""

import sqlalchemy as sa
from alembic import op

revision = "c3d4e5f6a7b8"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_memories",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "user_memories",
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_user_memories_user_expires",
        "user_memories",
        ["user_id", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_user_memories_user_expires", table_name="user_memories")
    op.drop_column("user_memories", "last_used_at")
    op.drop_column("user_memories", "expires_at")
