"""Vaani brain Hissa B: lambi yaad (memory) + feedback tables.

Har row owner-scoped hai (user_id FK, CASCADE). Memory consent ke bina
kabhi store nahi hoti: consent row na ho ya memory_enabled=False ho to
service layer write reject karta hai (fail-closed default).
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


MEMORY_KINDS = ("preference", "conversation_summary")
MEMORY_SOURCES = ("user", "assistant", "system")
FEEDBACK_VERDICTS = ("correct", "incorrect")
BRAIN_ROUTES = (
    "shopping", "email", "doctor", "form", "reminder", "bill", "travel",
    "emergency", "general", "shortcut", "scheduled", "buyer_guide",
)


class MemoryConsent(Base):
    """User ki explicit haan/na: bina haan ke memory store nahi hoti."""

    __tablename__ = "memory_consents"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    memory_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    consented_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821


class UserMemory(Base):
    """Ek yaad: pasand (preference) ya pichli baat ka summary."""

    __tablename__ = "user_memories"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    # Value hamesha PII-masked store hoti hai (service layer mask karta hai).
    value: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(
        String(20),
        default="user",
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
    # Retention: is samay ke baad yaad expired mani jati hai — context/list
    # me nahi aati aur lazy purge se mit jati hai. NULL = koi expiry nahi
    # (preference ka default; conversation_summary ka default 90 din,
    # service layer lagata hai).
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    # Aakhri baar context retrieval me istemal kab hui (store-only nahi,
    # istemal ka saboot aur retention ka aadhaar).
    last_used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("user_id", "kind", "key", name="uq_user_memories_user_kind_key"),
        CheckConstraint(
            "kind IN ('preference', 'conversation_summary')",
            name="ck_user_memories_kind",
        ),
        CheckConstraint(
            "source IN ('user', 'assistant', 'system')",
            name="ck_user_memories_source",
        ),
        Index("ix_user_memories_user_kind", "user_id", "kind"),
        Index("ix_user_memories_user_expires", "user_id", "expires_at"),
        Index(
            "ix_user_memories_user_updated",
            "user_id",
            text("updated_at DESC"),
        ),
        Index(
            "ix_user_memories_expires_partial",
            "expires_at",
            postgresql_where=text("expires_at IS NOT NULL"),
        ),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821


class Feedback(Base):
    """User ka sahi/galat feedback. Ye sirf eval set ki neev hai;
    isse koi model train nahi hota."""

    __tablename__ = "feedback"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    verdict: Mapped[str] = mapped_column(String(20), nullable=False)
    route: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # Teeno text fields PII-masked store hote hain.
    user_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    assistant_response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    correction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "verdict IN ('correct', 'incorrect')",
            name="ck_feedback_verdict",
        ),
        CheckConstraint(
            "route IS NULL OR route IN "
            "('shopping', 'email', 'doctor', 'form', 'reminder', 'bill', "
            "'travel', 'emergency', 'general', 'shortcut', 'scheduled', "
            "'buyer_guide')",
            name="ck_feedback_route",
        ),
        Index("ix_feedback_user_created", "user_id", "created_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821
