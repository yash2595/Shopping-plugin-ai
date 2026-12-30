"""Sender confirmation asal provider se bandha: generic smtp/http
aur microsoft_graph bhi imaandaar roop se store ho sakta hai,
sirf gmail/outlook ka jhootha label nahi.

Revision ID: l9f0a1b2c3d4
Revises: k8e9f0a1b2c3
"""

from typing import Sequence, Union

from alembic import op

revision: str = "l9f0a1b2c3d4"
down_revision: Union[str, Sequence[str], None] = "k8e9f0a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_email_drafts_sender_provider", "email_drafts", type_="check"
    )
    op.create_check_constraint(
        "ck_email_drafts_sender_provider",
        "email_drafts",
        "sender_provider IS NULL OR sender_provider IN "
        "('gmail','outlook','smtp','http','microsoft_graph')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE email_drafts SET sender_provider = NULL "
        "WHERE sender_provider NOT IN ('gmail','outlook')"
    )
    op.drop_constraint(
        "ck_email_drafts_sender_provider", "email_drafts", type_="check"
    )
    op.create_check_constraint(
        "ck_email_drafts_sender_provider",
        "email_drafts",
        "sender_provider IS NULL OR sender_provider IN "
        "('gmail','outlook')",
    )
