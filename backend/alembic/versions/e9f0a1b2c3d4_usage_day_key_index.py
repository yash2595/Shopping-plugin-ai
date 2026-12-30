"""Index usage_counters by (day, key) for global-cap admission sums.

Revision ID: e9f0a1b2c3d4
Revises: d8a6b94f2c13
"""

from alembic import op

revision = "e9f0a1b2c3d4"
down_revision = "d8a6b94f2c13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_usage_counters_day_key", "usage_counters", ["day", "key"])


def downgrade() -> None:
    op.drop_index("ix_usage_counters_day_key", table_name="usage_counters")
