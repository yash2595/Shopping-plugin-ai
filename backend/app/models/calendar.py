"""Calendar tables: reminders + bills/recharges.

Reminder ka samay timezone-aware hai; ``next_remind_at`` woh agla
pal hai jab worker notification banayega (status active par hi).
``last_notified_for`` claim ka saboot hai: jis due pal ke liye
notification ban chuki, wahi pal dobara kabhi claim nahi hoga.

Bill sirf record hai — asli payment yahan kabhi nahi hota.
``amount_inr`` user ka bataya hua hai ya null; invent kabhi nahi.
``anchor_day`` monthly cycle ka asal din yaad rakhta hai taaki
31 Jan -> 28 Feb ke baad March me 28 par atke nahi, 31 par wapas
aaye. ``last_notified_due_date`` ek cycle me ek hi due-soon
notification pakka karta hai.
"""

import decimal
import uuid
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

REMINDER_RECURRENCES = ("none", "daily", "weekly", "monthly")
REMINDER_STATUSES = ("active", "done", "cancelled")
BILL_KINDS = ("bill", "recharge")
BILL_RECURRENCES = ("none", "monthly", "weekly")
BILL_STATUSES = ("pending", "paid")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    remind_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    recurrence: Mapped[str] = mapped_column(
        String(20), default="none", nullable=False
    )
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="active", nullable=False
    )
    next_remind_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_notified_for: Mapped[Optional[datetime]] = mapped_column(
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
            "recurrence IN ('none','daily','weekly','monthly')",
            name="ck_reminders_recurrence",
        ),
        CheckConstraint(
            "status IN ('active','done','cancelled')",
            name="ck_reminders_status",
        ),
        CheckConstraint(
            "status <> 'active' OR next_remind_at IS NOT NULL",
            name="ck_reminders_active_next",
        ),
        Index(
            "ix_reminders_user_status_next",
            "user_id",
            "status",
            "next_remind_at",
        ),
        Index("ix_reminders_due", "status", "next_remind_at"),
    )

    user = relationship("User")


class Bill(Base):
    __tablename__ = "bills"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    amount_inr: Mapped[Optional[decimal.Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    recurrence: Mapped[str] = mapped_column(
        String(20), default="none", nullable=False
    )
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False
    )
    anchor_day: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    last_notified_due_date: Mapped[Optional[date]] = mapped_column(
        Date, nullable=True
    )
    paid_at: Mapped[Optional[datetime]] = mapped_column(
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
            "kind IN ('bill','recharge')", name="ck_bills_kind"
        ),
        CheckConstraint(
            "recurrence IN ('none','monthly','weekly')",
            name="ck_bills_recurrence",
        ),
        CheckConstraint(
            "status IN ('pending','paid')", name="ck_bills_status"
        ),
        CheckConstraint(
            "amount_inr IS NULL OR amount_inr > 0",
            name="ck_bills_amount_positive",
        ),
        CheckConstraint(
            "anchor_day IS NULL OR (anchor_day >= 1 AND anchor_day <= 31)",
            name="ck_bills_anchor_day",
        ),
        Index("ix_bills_user_status_due", "user_id", "status", "due_date"),
        Index("ix_bills_due", "status", "due_date"),
    )

    user = relationship("User")
