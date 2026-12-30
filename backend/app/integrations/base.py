"""Integration provider interfaces: email bhejna aur appointment booking.

Niyam jo har adapter par laagu hain:
- Provider ka asal jawab hi saboot hai: message id / confirmation id /
  slot sirf provider ke jawab se, invent kabhi nahi.
- Fail ho to imaandaar wajah: provider error code (jaise smtp_550,
  http_401) — secret, PII ya provider ka raw text kabhi nahi.
- Key/password sirf server config (.env) se, header/login me; URL me
  kabhi nahi, log me kabhi nahi.
- Provider configured na ho to stub adapter hai: sent/booked false,
  wajah saaf ("account juda nahi hai").
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Protocol


@dataclass(frozen=True)
class EmailMessage:
    to_address: str
    subject: str
    body_text: str
    idempotency_key: str


@dataclass(frozen=True)
class EmailSendResult:
    sent: bool
    provider: str  # none|smtp|http|gmail|outlook|microsoft_graph
    provider_message_id: Optional[str] = None
    error_code: Optional[str] = None
    # User ko dikhane layak imaandaar wajah (Hinglish), secret/PII
    # bina. Fail par wajah; Graph 202 jaise safal par bhi note ho
    # sakta hai (provider ne message id nahi diya) — id invent
    # kabhi nahi, provider_message_id tab None rehta hai.
    reason: Optional[str] = None


@dataclass(frozen=True)
class BookingRequestData:
    provider_name: str
    reason: Optional[str]
    preferred_start: Optional[datetime]
    preferred_end: Optional[datetime]
    contact_phone: Optional[str]
    notes: Optional[str]
    idempotency_key: str


@dataclass(frozen=True)
class BookingResult:
    booked: bool
    provider: str  # none | http
    confirmation_id: Optional[str] = None
    slot_start: Optional[datetime] = None
    slot_end: Optional[datetime] = None
    error_code: Optional[str] = None
    reason: Optional[str] = None


class EmailProvider(Protocol):
    name: str

    def send(self, message: EmailMessage) -> EmailSendResult: ...


class BookingProvider(Protocol):
    name: str

    def book(self, request: BookingRequestData) -> BookingResult: ...


NOT_CONFIGURED_EMAIL_REASON = (
    "Email account juda nahi hai, isliye email bheja nahi gaya. "
    "Draft surakshit hai; account judne ke baad bhej sakte ho."
)
NOT_CONFIGURED_BOOKING_REASON = (
    "Booking account juda nahi hai, isliye appointment book nahi hua."
)


class StubEmailProvider:
    """EMAIL_PROVIDER=none: kuch bhejta nahi, imaandaari se kehta hai."""

    name = "none"

    def send(self, message: EmailMessage) -> EmailSendResult:
        return EmailSendResult(
            sent=False,
            provider=self.name,
            error_code="EMAIL_NOT_CONFIGURED",
            reason=NOT_CONFIGURED_EMAIL_REASON,
        )


class StubBookingProvider:
    """BOOKING_PROVIDER=none: kuch book nahi karta, token invent nahi."""

    name = "none"

    def book(self, request: BookingRequestData) -> BookingResult:
        return BookingResult(
            booked=False,
            provider=self.name,
            error_code="BOOKING_NOT_CONFIGURED",
            reason=NOT_CONFIGURED_BOOKING_REASON,
        )
