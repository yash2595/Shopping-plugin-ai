"""Travel plan table: yatra ke slots, capture hue options, chuna option.

Design ke pakke niyam:
- Plan owner-scoped hai; user mit te hi plan bhi mit ta hai (CASCADE).
- Options frontend capture se aate hain (asal page par dikha data);
  server keemat/rating/samaya kabhi invent nahi karta — jo capture
  me nahi tha woh JSON me null rehta hai. Options list bounded hai
  (adhiktam 30), check constraint DB par bhi yahi rokta hai.
- Booking/payment asal me yahan hota hi nahi. ``confirm_token_hash``
  sirf ek-baar ka confirmation gate hai: asal token kabhi store
  nahi hota, sirf uska SHA-256 hash + expiry. Sahi token par bhi
  jawab imaandaar ``not_configured`` hai jab tak asal provider
  juda nahi.
- ``reminder_id`` / ``bill_id`` us asal Reminder/Bill ki taraf
  ishara hai jo plan se bana; woh row mit jaye to FK SET NULL se
  plan bacha rehta hai aur dobara ban sakta hai.
"""

import decimal
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

TRAVEL_MODES = ("train", "flight", "hotel")
TRAVEL_STATUSES = ("draft", "options_ready", "selected", "cancelled")
MAX_TRAVEL_OPTIONS = 30


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TravelPlan(Base):
    __tablename__ = "travel_plans"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    origin: Mapped[Optional[str]] = mapped_column(
        String(120), nullable=True
    )
    destination: Mapped[str] = mapped_column(String(120), nullable=False)
    travel_date: Mapped[date] = mapped_column(Date, nullable=False)
    return_date: Mapped[Optional[date]] = mapped_column(
        Date, nullable=True
    )
    travellers: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )
    nights: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    budget_inr: Mapped[Optional[decimal.Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), default="draft", nullable=False
    )
    options: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    # none_as_null: Python None SQL NULL bane, JSON 'null' nahi —
    # warna selected_object check constraint fail hota hai.
    selected_option: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    reminder_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reminders.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    bill_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bills.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    # Booking gate: sirf hash + expiry; asal token kabhi store nahi.
    confirm_token_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    confirm_expires_at: Mapped[Optional[datetime]] = mapped_column(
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
            "mode IN ('train','flight','hotel')",
            name="ck_travel_plans_mode",
        ),
        CheckConstraint(
            "status IN ('draft','options_ready','selected','cancelled')",
            name="ck_travel_plans_status",
        ),
        CheckConstraint(
            "travellers >= 1 AND travellers <= 20",
            name="ck_travel_plans_travellers",
        ),
        CheckConstraint(
            "nights IS NULL OR (nights >= 1 AND nights <= 60)",
            name="ck_travel_plans_nights",
        ),
        CheckConstraint(
            "budget_inr IS NULL OR budget_inr > 0",
            name="ck_travel_plans_budget_positive",
        ),
        CheckConstraint(
            "return_date IS NULL OR return_date >= travel_date",
            name="ck_travel_plans_return_after_travel",
        ),
        CheckConstraint(
            "jsonb_typeof(options) = 'array' "
            "AND jsonb_array_length(options) <= 30",
            name="ck_travel_plans_options_bounded",
        ),
        CheckConstraint(
            "selected_option IS NULL "
            "OR jsonb_typeof(selected_option) = 'object'",
            name="ck_travel_plans_selected_object",
        ),
        CheckConstraint(
            "(confirm_token_hash IS NULL AND confirm_expires_at IS NULL) "
            "OR (confirm_token_hash IS NOT NULL "
            "AND confirm_expires_at IS NOT NULL "
            "AND char_length(confirm_token_hash) = 64)",
            name="ck_travel_plans_confirm_gate_shape",
        ),
        Index(
            "ix_travel_plans_user_status_date",
            "user_id",
            "status",
            "travel_date",
        ),
        Index("ix_travel_plans_travel_date", "travel_date"),
    )

    user = relationship("User")
    reminder = relationship("Reminder")
    bill = relationship("Bill")

