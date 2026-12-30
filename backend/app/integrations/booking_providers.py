"""Appointment booking HTTP adapter ka dhaancha.

Contract:
  POST {BOOKING_HTTP_ENDPOINT}
  Authorization: Bearer {BOOKING_HTTP_API_KEY}  (header me, URL me kabhi nahi)
  Idempotency-Key: {key}
  JSON: {"provider_name": ..., "reason": ..., "preferred_start": ISO|null,
         "preferred_end": ISO|null, "contact_phone": ...|null,
         "notes": ...|null, "idempotency_key": ...}
  Safal jawab (2xx): JSON me confirmation id zaroor ho
  ("confirmation_id" | "booking_id" | "id"); slot provider de to
  "slot_start"/"slot_end" (ya "start"/"end") ISO datetime. Confirmation
  id na mile to booked daava kabhi nahi — imaandaar fail. Slot/confirmation
  invent kabhi nahi hota, sirf provider ke asal jawab se aata hai.
"""

import logging
from datetime import datetime
from typing import Optional

import httpx

from app.integrations.base import BookingRequestData, BookingResult

logger = logging.getLogger("ai_shopping_copilot.integrations")


def _fail(code: str, reason: str) -> BookingResult:
    # Log me sirf code; phone/naam/notes/secret kabhi nahi.
    logger.warning("booking failed provider=http code=%s", code)
    return BookingResult(
        booked=False, provider="http", error_code=code, reason=reason
    )


def _parse_dt(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed


class HttpBookingProvider:
    name = "http"

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        timeout_seconds: float = 15,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.endpoint = endpoint
        self._api_key = api_key
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def book(self, request: BookingRequestData) -> BookingResult:
        payload = {
            "provider_name": request.provider_name,
            "reason": request.reason,
            "preferred_start": (
                request.preferred_start.isoformat()
                if request.preferred_start
                else None
            ),
            "preferred_end": (
                request.preferred_end.isoformat() if request.preferred_end else None
            ),
            "contact_phone": request.contact_phone,
            "notes": request.notes,
            "idempotency_key": request.idempotency_key,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Idempotency-Key": request.idempotency_key,
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(
                timeout=self.timeout_seconds, transport=self._transport
            ) as client:
                response = client.post(self.endpoint, json=payload, headers=headers)
        except httpx.HTTPError:
            return _fail(
                "http_unreachable",
                "Booking provider tak pahuncha nahi gaya; appointment book "
                "nahi hua. Thodi der baad dobara koshish karo.",
            )
        if response.status_code >= 300:
            return _fail(
                f"http_{response.status_code}",
                f"Booking provider ne booking mana ki "
                f"(code {response.status_code}); appointment book nahi hua.",
            )
        try:
            data = response.json()
        except ValueError:
            data = None
        confirmation_id = None
        slot_start = slot_end = None
        if isinstance(data, dict):
            raw = (
                data.get("confirmation_id")
                or data.get("booking_id")
                or data.get("id")
            )
            if isinstance(raw, (str, int)) and str(raw).strip():
                confirmation_id = str(raw).strip()[:255]
            slot_start = _parse_dt(data.get("slot_start") or data.get("start"))
            slot_end = _parse_dt(data.get("slot_end") or data.get("end"))
        if not confirmation_id:
            return _fail(
                "http_invalid_response",
                "Booking provider ne confirmation id nahi diya, isliye "
                "book hua pakka nahi kaha ja sakta.",
            )
        logger.info("appointment booked provider=http")
        return BookingResult(
            booked=True,
            provider=self.name,
            confirmation_id=confirmation_id,
            slot_start=slot_start,
            slot_end=slot_end,
        )
