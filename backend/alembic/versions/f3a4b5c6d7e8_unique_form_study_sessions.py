"""Unique round: form-saathi sessions + study sessions.

Form jawab PII hain: answers_encrypted/pending_encrypted me sirf
AES-256-GCM ciphertext, masked_answers/pending_masked me masked roop.
Plain jawab ka koi column hai hi nahi. Study varnan masked store
hota hai, model_trained hamesha false (check constraint se pakka).

Revision ID: f3a4b5c6d7e8
Revises: a2b3c4d5e6f8
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f3a4b5c6d7e8"
down_revision: Union[str, Sequence[str], None] = "a2b3c4d5e6f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "study_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("description_masked", sa.Text(), nullable=False),
        sa.Column("description_hash", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "plan", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("learning_mode", sa.String(length=30), nullable=False),
        sa.Column("model_trained", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "feedback_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("memory_linked", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(
            "learning_mode IN ('rules_fallback')",
            name="ck_study_sessions_learning_mode",
        ),
        sa.CheckConstraint(
            "model_trained = false", name="ck_study_sessions_not_trained"
        ),
        sa.CheckConstraint(
            "status IN ('ready')", name="ck_study_sessions_status"
        ),
        sa.ForeignKeyConstraint(
            ["feedback_id"], ["feedback.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_study_sessions_user_created",
        "study_sessions",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_study_sessions_updated", "study_sessions", ["updated_at"]
    )
    op.create_index(
        op.f("ix_study_sessions_user_id"), "study_sessions", ["user_id"]
    )
    op.create_table(
        "form_saathi_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "study_session_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("template_id", sa.String(length=20), nullable=False),
        sa.Column("form_title", sa.String(length=150), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("current_index", sa.Integer(), nullable=False),
        sa.Column("answers_encrypted", sa.Text(), nullable=True),
        sa.Column(
            "masked_answers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("pending_field_id", sa.String(length=64), nullable=True),
        sa.Column("pending_encrypted", sa.Text(), nullable=True),
        sa.Column("pending_masked", sa.String(length=300), nullable=True),
        sa.Column("pending_skipped", sa.Boolean(), nullable=False),
        sa.Column("confirmation_phrase", sa.String(length=60), nullable=False),
        sa.Column("submit_attempts", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.CheckConstraint(
            "template_id IN "
            "('college','sarkari','general','custom','study')",
            name="ck_form_saathi_template",
        ),
        sa.CheckConstraint(
            "status IN ('in_progress','awaiting_field_confirmation',"
            "'awaiting_submit_confirmation','ready_to_submit')",
            name="ck_form_saathi_status",
        ),
        sa.CheckConstraint(
            "current_index >= 0", name="ck_form_saathi_current_index"
        ),
        sa.ForeignKeyConstraint(
            ["study_session_id"],
            ["study_sessions.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_form_saathi_user_status",
        "form_saathi_sessions",
        ["user_id", "status"],
    )
    op.create_index(
        "ix_form_saathi_user_updated",
        "form_saathi_sessions",
        ["user_id", sa.text("updated_at DESC")],
    )
    op.create_index(
        "ix_form_saathi_status_updated",
        "form_saathi_sessions",
        ["status", "updated_at"],
    )
    op.create_index(
        op.f("ix_form_saathi_sessions_study_session_id"),
        "form_saathi_sessions",
        ["study_session_id"],
    )
    op.create_index(
        op.f("ix_form_saathi_sessions_user_id"),
        "form_saathi_sessions",
        ["user_id"],
    )


def downgrade() -> None:
    # Form/study data (encrypted PII samet) downgrade par mit jata hai;
    # disposable ke bahar pehle masked export le lo.
    op.drop_table("form_saathi_sessions")
    op.drop_table("study_sessions")
