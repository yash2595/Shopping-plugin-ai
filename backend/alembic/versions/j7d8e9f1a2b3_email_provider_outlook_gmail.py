"""Email provider: gmail/outlook/microsoft_graph bhi chalega.

Official mail Outlook/Microsoft 365 se jata hai, sirf Gmail nahi.
Sirf ck_email_send_attempts_provider check constraint badalta hai.

Downgrade: naye provider wale attempt rows ka provider 'http' ho
jata hai (attempt bacha rehta hai), phir purana constraint lagta hai.

Revision ID: j7d8e9f1a2b3
Revises: i6c7d8e9f1a2
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "j7d8e9f1a2b3"
down_revision: Union[str, Sequence[str], None] = "i6c7d8e9f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "email_drafts", sa.Column("sender_provider", sa.String(20), nullable=True)
    )
    op.add_column(
        "email_drafts",
        sa.Column("sender_from_address", sa.String(254), nullable=True),
    )
    op.create_check_constraint(
        "ck_email_drafts_sender_provider",
        "email_drafts",
        "sender_provider IS NULL OR sender_provider IN ('gmail','outlook')",
    )
    op.drop_constraint(
        "ck_email_send_attempts_provider", "email_send_attempts", type_="check"
    )
    op.create_check_constraint(
        "ck_email_send_attempts_provider",
        "email_send_attempts",
        "provider IN ('none','smtp','http','gmail','outlook',"
        "'microsoft_graph')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE email_send_attempts SET provider = 'http' "
        "WHERE provider IN ('gmail','outlook','microsoft_graph')"
    )
    op.drop_constraint(
        "ck_email_send_attempts_provider", "email_send_attempts", type_="check"
    )
    op.create_check_constraint(
        "ck_email_send_attempts_provider",
        "email_send_attempts",
        "provider IN ('none','smtp','http')",
    )
    op.drop_constraint(
        "ck_email_drafts_sender_provider", "email_drafts", type_="check"
    )
    op.drop_column("email_drafts", "sender_from_address")
    op.drop_column("email_drafts", "sender_provider")
