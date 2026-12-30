"""Integration API schemas: email draft/send, appointment request/book.

Header injection yahin rukta hai: recipient/subject/provider_name me
newline ya control character aaye to 422. Bhejna/book karna do-step
hai — confirm-intent summary + hash + token deta hai, send/book usi
token aur idempotency_key ke saath hota hai. Bina gate ke 409.
"""

import re
import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import Field, field_validator, model_validator

from app.config import is_valid_email_address
from app.schemas.common import BaseSchema

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()-]{5,30}$")


def _no_header_injection(value: str, field: str) -> str:
    if _CONTROL_RE.search(value):
        raise ValueError(f"{field} me newline/control character nahi chalega")
    return value.strip()


class EmailDraftCreate(BaseSchema):
    recipient_email: str = Field(min_length=3, max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    # Asal seema config EMAIL_MAX_BODY_CHARS se service lagati hai;
    # schema ki upari seema sirf ghair-mamooli bade payload ke liye.
    body_text: str = Field(min_length=1, max_length=200000)

    @field_validator("recipient_email")
    @classmethod
    def _recipient(cls, value: str) -> str:
        value = _no_header_injection(value, "recipient_email")
        if not is_valid_email_address(value):
            raise ValueError("recipient_email sahi email pata nahi hai")
        return value

    @field_validator("subject")
    @classmethod
    def _subject(cls, value: str) -> str:
        value = _no_header_injection(value, "subject")
        if not value:
            raise ValueError("subject khaali nahi ho sakta")
        return value

    @field_validator("body_text")
    @classmethod
    def _body(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("body_text me NUL nahi chalega")
        if not value.strip():
            raise ValueError("body_text khaali nahi ho sakta")
        return value


class EmailDraftRead(BaseSchema):
    id: uuid.UUID
    recipient_email: str
    subject: str
    body_text: str
    status: Literal["draft", "sent"]
    sender_provider: Optional[
        Literal["gmail", "outlook", "smtp", "http", "microsoft_graph"]
    ] = None
    sender_from_address: Optional[str] = None
    content_hash: str
    sent_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class EmailSenderConfirmation(BaseSchema):
    """Bhejne se pehle compulsory: asal provider, kaun si id se.

    Gmail/Outlook ke alawa server ka generic smtp/http ya
    Microsoft Graph bhi imaandaar roop se bola ja sakta hai —
    service use server par asal jude provider/id se bandhti hai,
    bemel par 409."""

    sender_provider: Literal[
        "gmail", "outlook", "smtp", "http", "microsoft_graph"
    ]
    sender_from_address: str = Field(min_length=3, max_length=254)

    @field_validator("sender_from_address")
    @classmethod
    def _from(cls, value: str) -> str:
        value = _no_header_injection(value, "sender_from_address")
        if not is_valid_email_address(value):
            raise ValueError("sender_from_address sahi email pata nahi hai")
        return value


class EmailConfirmIntentRead(BaseSchema):
    """Pehla step: user ko summary/hash dikhao, haan mile tab token se
    bhejo. Token ek baar ka hai aur samay-seema ke saath hai."""

    draft_id: uuid.UUID
    recipient_email: str
    sender_provider: Literal[
        "gmail", "outlook", "smtp", "http", "microsoft_graph"
    ]
    sender_from_address: str
    subject: str
    body_length: int
    content_hash: str
    summary: str
    confirm_token: str
    expires_at: datetime


class EmailSendRequest(EmailSenderConfirmation):
    confirm_token: str = Field(min_length=10, max_length=200)
    idempotency_key: str = Field(
        min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:-]+$"
    )

    @field_validator("confirm_token")
    @classmethod
    def _token(cls, value: str) -> str:
        return _no_header_injection(value, "confirm_token")


class EmailSendRead(BaseSchema):
    draft_id: uuid.UUID
    attempt_id: uuid.UUID
    sent: bool
    status: Literal["sending", "sent", "failed", "not_configured"]
    provider: Literal[
        "none", "smtp", "http", "gmail", "outlook", "microsoft_graph"
    ]
    provider_message_id: Optional[str] = None
    error_code: Optional[str] = None
    reason: Optional[str] = None
    idempotent_replay: bool = False


class AppointmentRequestCreate(BaseSchema):
    provider_name: str = Field(min_length=1, max_length=200)
    reason: Optional[str] = Field(default=None, max_length=500)
    preferred_start: Optional[datetime] = None
    preferred_end: Optional[datetime] = None
    contact_phone: Optional[str] = Field(default=None, max_length=32)
    clinic_phone: Optional[str] = Field(default=None, max_length=32)
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("provider_name")
    @classmethod
    def _provider(cls, value: str) -> str:
        value = _no_header_injection(value, "provider_name")
        if not value:
            raise ValueError("provider_name khaali nahi ho sakta")
        return value

    @field_validator("reason", "notes")
    @classmethod
    def _text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if "\x00" in value:
            raise ValueError("text me NUL nahi chalega")
        return value.strip() or None

    @field_validator("contact_phone", "clinic_phone")
    @classmethod
    def _phone(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = _no_header_injection(value, "phone")
        if not value:
            return None
        if not _PHONE_RE.match(value):
            raise ValueError("phone number sahi nahi lagta")
        return value

    @field_validator("preferred_start", "preferred_end")
    @classmethod
    def _aware(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and (
            value.tzinfo is None or value.utcoffset() is None
        ):
            raise ValueError(
                "preferred_start/preferred_end timezone-aware ISO "
                "hona chahiye (jaise 2027-01-15T10:00:00+05:30)"
            )
        return value

    @model_validator(mode="after")
    def _window(self):
        if (
            self.preferred_start
            and self.preferred_end
            and self.preferred_end <= self.preferred_start
        ):
            raise ValueError("preferred_end preferred_start ke baad hona chahiye")
        return self


class AppointmentRequestRead(BaseSchema):
    id: uuid.UUID
    provider_name: str
    reason: Optional[str] = None
    preferred_start: Optional[datetime] = None
    preferred_end: Optional[datetime] = None
    contact_phone: Optional[str] = None
    clinic_phone: Optional[str] = None
    notes: Optional[str] = None
    status: Literal["requested", "booked"]
    content_hash: str
    confirmation_id: Optional[str] = None
    slot_start: Optional[datetime] = None
    slot_end: Optional[datetime] = None
    booked_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class AppointmentConfirmIntentRead(BaseSchema):
    appointment_request_id: uuid.UUID
    provider_name: str
    preferred_start: Optional[datetime] = None
    preferred_end: Optional[datetime] = None
    content_hash: str
    summary: str
    confirm_token: str
    expires_at: datetime


class AppointmentBookRequest(BaseSchema):
    confirm_token: str = Field(min_length=10, max_length=200)
    idempotency_key: str = Field(
        min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:-]+$"
    )

    @field_validator("confirm_token")
    @classmethod
    def _token(cls, value: str) -> str:
        return _no_header_injection(value, "confirm_token")


class AppointmentBookRead(BaseSchema):
    appointment_request_id: uuid.UUID
    attempt_id: uuid.UUID
    booked: bool
    status: Literal["booking", "booked", "failed", "not_configured"]
    provider: Literal["none", "http"]
    confirmation_id: Optional[str] = None
    slot_start: Optional[datetime] = None
    slot_end: Optional[datetime] = None
    error_code: Optional[str] = None
    reason: Optional[str] = None
    # Book na ho to agla kadam: user ka diya clinic number ho to wahi,
    # warna saaf salah — number invent kabhi nahi.
    next_step: Optional[str] = None
    idempotent_replay: bool = False
