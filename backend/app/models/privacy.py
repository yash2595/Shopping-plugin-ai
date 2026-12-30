"""Privacy: consent ka append-only event record.

Har baar user kisi cheez ki izaazat deta ya hatata hai, ek nayi row
banti hai — purani row kabhi edit nahi hoti (koi update/delete API
nahi hai). Sirf user ke khud ke data-erasure / account-delete par ye
rows bhi mit ti hain, kyunki wo bhi usi ka personal data hai.

consent_type aaj 'memory' hai; aage 'cloud_processing' aur
'page_capture' isi table me jud sakte hain bina schema badle.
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
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


CONSENT_TYPES = ("memory", "cloud_processing", "page_capture")
CONSENT_ACTIONS = ("granted", "revoked")


class ConsentEvent(Base):
    """Ek consent badlaav ka saboot: kab, kis cheez ka, pehle kya tha,
    ab kya hai, aur band karte waqt purana data mita ya nahi."""

    __tablename__ = "consent_events"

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
    consent_type: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    previous_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    new_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Consent band karte waqt purana data mitane ka option chuna gaya tha?
    delete_existing: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    # Us safai me asal me kitni rows miti (None = safai maangi hi nahi).
    deleted_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    source: Mapped[str] = mapped_column(
        String(30),
        default="api",
        nullable=False,
    )
    policy_version: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "consent_type IN ('memory', 'cloud_processing', 'page_capture')",
            name="ck_consent_events_type",
        ),
        CheckConstraint(
            "action IN ('granted', 'revoked')",
            name="ck_consent_events_action",
        ),
        CheckConstraint(
            "deleted_count IS NULL OR deleted_count >= 0",
            name="ck_consent_events_deleted_count",
        ),
        Index("ix_consent_events_user_created", "user_id", "created_at"),
        Index(
            "ix_consent_events_user_type_created",
            "user_id",
            "consent_type",
            "created_at",
        ),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821
