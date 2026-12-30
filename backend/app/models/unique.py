"""Unique round tables: form-saathi sessions + study sessions.

Form jawab PII hain: ``answers_encrypted``/``pending_encrypted`` me
sirf AES-256-GCM ciphertext (app.services.form_crypto) jata hai,
saath me masked roop (``masked_answers``/``pending_masked``) jo
response/export me dikh sakta hai. Plain jawab kisi column me nahi.
Field definition (label/type/options) page se padhi hui hai, sanitized
aur bounded; woh PII nahi mani jati par uspar bhi PII-pattern masking
lagti hai.

Study session on-the-spot seekhne ka record hai: varnan masked store
hota hai, plan rules se banta hai, ``model_trained`` hamesha False —
feedback/yaad se judta hai par koi model train hone ka daava nahi.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


FORM_SESSION_STATUSES = (
    "in_progress",
    "awaiting_field_confirmation",
    "awaiting_submit_confirmation",
    "ready_to_submit",
)
FORM_TEMPLATES = ("college", "sarkari", "general", "custom", "study")


class StudySession(Base):
    __tablename__ = "study_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    # Varnan sirf masked roop me; hash asal varnan ki pehchan ke liye
    # hai par export me kabhi nahi jata (brute-force se bachaav).
    description_masked: Mapped[str] = mapped_column(Text, nullable=False)
    description_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fields: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    plan: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    learning_mode: Mapped[str] = mapped_column(
        String(30), default="rules_fallback", nullable=False
    )
    model_trained: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), default="ready", nullable=False
    )
    feedback_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("feedback.id", ondelete="SET NULL"),
        nullable=True,
    )
    memory_linked: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "learning_mode IN ('rules_fallback')",
            name="ck_study_sessions_learning_mode",
        ),
        CheckConstraint(
            "model_trained = false", name="ck_study_sessions_not_trained"
        ),
        CheckConstraint(
            "status IN ('ready')", name="ck_study_sessions_status"
        ),
        Index(
            "ix_study_sessions_user_created",
            "user_id",
            text("created_at DESC"),
        ),
        Index("ix_study_sessions_updated", "updated_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821


class FormSaathiSession(Base):
    __tablename__ = "form_saathi_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    study_session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("study_sessions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    # college/sarkari/general template, custom = client fields,
    # study = study session ke fields.
    template_id: Mapped[str] = mapped_column(String(20), nullable=False)
    form_title: Mapped[Optional[str]] = mapped_column(
        String(150), nullable=True
    )
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fields: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(40), default="in_progress", nullable=False
    )
    current_index: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    # Final (confirm hue) jawab: ciphertext + masked. Plain kabhi nahi.
    answers_encrypted: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    masked_answers: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False
    )
    # Pending (confirmation ka intezaar) jawab bhi encrypted hi rehta
    # hai; haan mile tabhi final me jata hai, na mile to mit jata hai.
    pending_field_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    pending_encrypted: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    pending_masked: Mapped[Optional[str]] = mapped_column(
        String(300), nullable=True
    )
    pending_skipped: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    confirmation_phrase: Mapped[str] = mapped_column(
        String(60), nullable=False
    )
    submit_attempts: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    version: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )
    ready_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "template_id IN ('college','sarkari','general','custom','study')",
            name="ck_form_saathi_template",
        ),
        CheckConstraint(
            "status IN ('in_progress','awaiting_field_confirmation',"
            "'awaiting_submit_confirmation','ready_to_submit')",
            name="ck_form_saathi_status",
        ),
        CheckConstraint(
            "current_index >= 0", name="ck_form_saathi_current_index"
        ),
        Index(
            "ix_form_saathi_user_status",
            "user_id",
            "status",
        ),
        Index(
            "ix_form_saathi_user_updated",
            "user_id",
            text("updated_at DESC"),
        ),
        Index("ix_form_saathi_status_updated", "status", "updated_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821
    study_session: Mapped[Optional[StudySession]] = relationship(
        "StudySession"
    )
