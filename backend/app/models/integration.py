"""Integrations tables: email drafts/send attempts, appointment
requests/booking attempts, aur audit record.

Har row owner-scoped (user_id FK CASCADE). Idempotency DB unique
constraint se bandhi hai: (user_id, idempotency_key) ek hi attempt —
dobara bhejna duplicate email/booking kabhi nahi banata, purana
result wapas aata hai.

Audit me poora content kabhi nahi: sirf masked recipient, content ka
hash + length, provider aur outcome. Confirmation token ka sirf hash
store hota hai, raw token kabhi nahi.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


EMAIL_DRAFT_STATUSES = ("draft", "sent")
EMAIL_ATTEMPT_STATUSES = ("sending", "sent", "failed", "not_configured")
APPOINTMENT_STATUSES = ("requested", "booked")
BOOKING_ATTEMPT_STATUSES = ("booking", "booked", "failed", "not_configured")
AUDIT_ACTIONS = ("email_send", "appointment_book")
AUDIT_OUTCOMES = ("sent", "booked", "failed", "not_configured")


class EmailDraft(Base):
    """User ka email draft. Bhejna do-step confirmation gate se hota
    hai: confirm-intent token ka hash + content hash yahin bandha hai,
    taaki token sirf wahi draft, wahi content bhej sake."""

    __tablename__ = "email_drafts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    recipient_email: Mapped[str] = mapped_column(String(254), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Confirmation gate: raw token kabhi store nahi, sirf hash.
    confirm_token_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    confirm_content_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    confirm_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Bhejne se pehle user ka pakka sender confirmation: asal
    # provider (gmail/outlook/smtp/http/microsoft_graph), aur kaun
    # si id se. Bina iske send kabhi nahi.
    sender_provider: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True
    )
    sender_from_address: Mapped[Optional[str]] = mapped_column(
        String(254), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','sent')", name="ck_email_drafts_status"
        ),
        CheckConstraint(
            "sender_provider IS NULL OR sender_provider IN "
            "('gmail','outlook','smtp','http','microsoft_graph')",
            name="ck_email_drafts_sender_provider",
        ),
        Index("ix_email_drafts_user_created", "user_id", "created_at"),
        Index("ix_email_drafts_created", "created_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821


class EmailSendAttempt(Base):
    """Ek bhejne ki koshish: idempotency + provider message id + haal.
    Attempt provider call se PEHLE commit hota hai, taaki crash/retry
    par bhi dusra email na jaye."""

    __tablename__ = "email_send_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    draft_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("email_drafts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="sending", nullable=False
    )
    provider_message_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # api_token = do-step gate, workflow_gate = workflow confirmation.
    confirmed_via: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id", "idempotency_key", name="uq_email_send_attempts_user_key"
        ),
        CheckConstraint(
            "status IN ('sending','sent','failed','not_configured')",
            name="ck_email_send_attempts_status",
        ),
        CheckConstraint(
            "provider IN ('none','smtp','http','gmail','outlook',"
            "'microsoft_graph')",
            name="ck_email_send_attempts_provider",
        ),
        Index("ix_email_send_attempts_user_created", "user_id", "created_at"),
        Index("ix_email_send_attempts_created", "created_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821
    draft: Mapped["EmailDraft"] = relationship("EmailDraft")


class AppointmentRequest(Base):
    """Appointment ki maang: kiske paas, kab pasand hai, call number
    (user ne diya ho to wahi — invent kabhi nahi). Book hone par
    confirmation/slot sirf provider ke jawab se bharta hai."""

    __tablename__ = "appointment_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    provider_name: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    preferred_start: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    preferred_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # User ka apna contact number jo provider ko jayega (PII: audit/log
    # me hamesha masked, sirf owner ko API me poora dikhta hai).
    contact_phone: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )
    # Clinic/provider ka number jo USER ne diya — booking na ho to
    # next step me yahi dikhta hai, invent kabhi nahi.
    clinic_phone: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )
    notes: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="requested", nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_token_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    confirm_content_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    confirm_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    confirmation_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    slot_start: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    slot_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    booked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('requested','booked')",
            name="ck_appointment_requests_status",
        ),
        Index(
            "ix_appointment_requests_user_created", "user_id", "created_at"
        ),
        Index("ix_appointment_requests_created", "created_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821


class BookingAttempt(Base):
    """Ek booking koshish: idempotency + provider confirmation + haal."""

    __tablename__ = "booking_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    appointment_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("appointment_requests.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="booking", nullable=False
    )
    confirmation_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    slot_start: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    slot_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    confirmed_via: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id", "idempotency_key", name="uq_booking_attempts_user_key"
        ),
        CheckConstraint(
            "status IN ('booking','booked','failed','not_configured')",
            name="ck_booking_attempts_status",
        ),
        CheckConstraint(
            "provider IN ('none','http')", name="ck_booking_attempts_provider"
        ),
        Index("ix_booking_attempts_user_created", "user_id", "created_at"),
        Index("ix_booking_attempts_created", "created_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821
    appointment_request: Mapped["AppointmentRequest"] = relationship(
        "AppointmentRequest"
    )


class IntegrationAuditEvent(Base):
    """Kisne kab kya bheja/book kiya — recipient masked, content ka
    sirf hash + length. Poora content/secret yahan kabhi nahi.
    target_id par FK nahi: draft/request retention se mite to bhi
    audit apni retention tak rehta hai."""

    __tablename__ = "integration_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    recipient_masked: Mapped[Optional[str]] = mapped_column(
        String(254), nullable=True
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_length: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_message_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    confirmed_via: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "action IN ('email_send','appointment_book')",
            name="ck_integration_audit_events_action",
        ),
        CheckConstraint(
            "outcome IN ('sent','booked','failed','not_configured')",
            name="ck_integration_audit_events_outcome",
        ),
        CheckConstraint(
            "content_length >= 0", name="ck_integration_audit_events_length"
        ),
        Index(
            "ix_integration_audit_events_user_created", "user_id", "created_at"
        ),
        Index("ix_integration_audit_events_created", "created_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821
