"""Integration service: email draft/send aur appointment request/book.

Suraksha ke niyam yahin bandhe hain:
- Sab owner-scoped: dusre user ka draft/request har raaste par 404.
- Bhejna/book karna dangerous hai: do-step confirmation gate
  (confirm-intent summary+hash+ek-baar token, phir token ke saath
  send/book) ya workflow confirmation gate. Bina gate 409, executor
  (provider) tak baat pahunchti hi nahi.
- Idempotency: (user, idempotency_key) DB unique hai. Attempt
  provider call se pehle commit hota hai; wahi key dobara aaye to
  purana result wapas, dusra email/booking kabhi nahi.
- Provider configured na ho to imaandaar stub: sent/booked false,
  wajah saaf, booking me next step user ke diye number ke saath
  (number invent kabhi nahi).
- Audit me masked recipient + content hash/length hi jata hai; log me
  content/secret/PII kabhi nahi. Per-user roz ka cap config se hai.
"""

import hashlib
import hmac
import json
import logging
import secrets
import uuid
from datetime import datetime, time, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.integrations import (
    BookingProvider,
    BookingRequestData,
    EmailMessage,
    EmailProvider,
    build_booking_provider,
    build_email_provider,
)
from app.models.integration import (
    AppointmentRequest,
    BookingAttempt,
    EmailDraft,
    EmailSendAttempt,
    IntegrationAuditEvent,
)
from app.models.user import User
from app.services.text_safety import mask_secrets

logger = logging.getLogger("ai_shopping_copilot.integrations")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def email_content_hash(recipient: str, subject: str, body: str) -> str:
    return hashlib.sha256(
        f"{recipient}\n{subject}\n{body}".encode("utf-8")
    ).hexdigest()


def appointment_canonical(request) -> str:
    return json.dumps(
        {
            "provider_name": request.provider_name,
            "reason": request.reason,
            "preferred_start": (
                request.preferred_start.isoformat()
                if request.preferred_start
                else None
            ),
            "preferred_end": (
                request.preferred_end.isoformat()
                if request.preferred_end
                else None
            ),
            "contact_phone": request.contact_phone,
            "clinic_phone": request.clinic_phone,
            "notes": request.notes,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def appointment_content_hash(request) -> str:
    return hashlib.sha256(
        appointment_canonical(request).encode("utf-8")
    ).hexdigest()


def mask_email(address: str) -> str:
    local, _, domain = address.partition("@")
    if not domain:
        return "***"
    return f"{local[:1]}***@{domain}"


def mask_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 4:
        return "***"
    return f"***{digits[-4:]}"


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail={"code": code, "message": message}
    )


def _not_found(what: str) -> HTTPException:
    return _error(
        status.HTTP_404_NOT_FOUND, f"{what}_NOT_FOUND", f"{what.title()} not found"
    )


class IntegrationService:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        email_provider: Optional[EmailProvider] = None,
        booking_provider: Optional[BookingProvider] = None,
    ):
        self.settings = settings or get_settings()
        self.email_provider = email_provider or build_email_provider(self.settings)
        self.booking_provider = booking_provider or build_booking_provider(
            self.settings
        )

    # ---- email drafts ---------------------------------------------------
    def create_draft(self, db: Session, user: User, payload) -> EmailDraft:
        self._check_rate_limit(
            db,
            user,
            EmailDraft,
            self.settings.MAX_EMAIL_DRAFTS_PER_USER_PER_DAY,
            "RATE_LIMITED",
            "Aaj ke email draft ki seema poori ho gayi.",
        )
        if len(payload.body_text) > self.settings.EMAIL_MAX_BODY_CHARS:
            raise _error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "EMAIL_BODY_TOO_LARGE",
                f"Email body {self.settings.EMAIL_MAX_BODY_CHARS} characters "
                "se badi nahi ho sakti.",
            )
        # Bola/likha gaya password/OTP/CVV/PIN draft me plain kabhi
        # store nahi hoga — mask karke hi DB me jayega, aur content
        # hash bhi usi masked roop par bandhega taaki confirmation
        # gate wahi bheje jo store hai.
        subject, _ = mask_secrets(payload.subject)
        body_text, _ = mask_secrets(payload.body_text)
        draft = EmailDraft(
            user_id=user.id,
            recipient_email=payload.recipient_email,
            subject=subject,
            body_text=body_text,
            status="draft",
            content_hash=email_content_hash(
                payload.recipient_email, subject, body_text
            ),
        )
        db.add(draft)
        db.commit()
        db.refresh(draft)
        return draft

    def get_draft(
        self, db: Session, user: User, draft_id: uuid.UUID
    ) -> EmailDraft:
        draft = db.scalar(
            select(EmailDraft).where(
                EmailDraft.id == draft_id, EmailDraft.user_id == user.id
            )
        )
        if draft is None:
            raise _not_found("EMAIL_DRAFT")
        return draft

    def list_drafts(
        self, db: Session, user: User, *, limit: int = 50
    ) -> list[EmailDraft]:
        return list(
            db.scalars(
                select(EmailDraft)
                .where(EmailDraft.user_id == user.id)
                .order_by(EmailDraft.created_at.desc(), EmailDraft.id.desc())
                .limit(limit)
            ).all()
        )

    def _actual_sender(
        self,
    ) -> tuple[Optional[str], Optional[str], str, bool]:
        """Server par asal juda provider + bhejne wali id + label.

        Provider object hi asal saboot hai (wahi mail bhejega);
        settings usi se mel khaye to pakka, bemel ho to (None, None)
        fail-closed. Graph par asal sender mailbox user_id hai —
        EMAIL_FROM_ADDRESS wahan istemal hi nahi hota, isliye woh
        confirm ki gayi id kabhi nahi ban sakta. Generic smtp/http
        Gmail/Outlook nahi hai; label bhi wahi imaandaar wala milega.
        """
        provider = self.email_provider
        name = (getattr(provider, "name", "") or "").strip().lower()
        host = (getattr(provider, "host", "") or "").strip().lower()
        configured = (self.settings.EMAIL_PROVIDER or "none").strip().lower()

        def family_of(kind: str, smtp_host: str = "") -> Optional[str]:
            # Preset naam operator ki ghoshna hai (custom relay host
            # par bhi gmail/outlook preset wahi mana jayega); generic
            # smtp/http kabhi Gmail/Outlook nahi banta, jab tak host
            # khud unka na ho.
            if kind == "gmail" or smtp_host == "smtp.gmail.com":
                return "gmail"
            if kind in ("outlook", "microsoft_graph") or smtp_host in (
                "smtp.office365.com",
                "outlook.office365.com",
            ):
                return "outlook"
            if kind in ("smtp", "http"):
                return kind
            return None

        provider_family = family_of(name, host)
        settings_family = family_of(
            configured, (self.settings.EMAIL_SMTP_HOST or "").strip().lower()
        )
        if (
            provider_family
            and settings_family
            and provider_family != settings_family
        ):
            return None, None, "", False
        family = provider_family or settings_family
        if family is None:
            return None, None, "", False
        is_graph = "microsoft_graph" in (name, configured)

        if name == "microsoft_graph" or configured == "microsoft_graph":
            candidates = {
                (getattr(provider, "user_id", "") or "").strip().lower(),
                (self.settings.EMAIL_GRAPH_USER_ID or "").strip().lower(),
            } - {""}
        else:
            candidates = {
                (getattr(provider, "from_address", "") or "").strip().lower(),
                (self.settings.EMAIL_FROM_ADDRESS or "").strip().lower(),
            } - {""}
        label = {
            "gmail": "Gmail",
            "outlook": (
                "Outlook/Microsoft 365" if is_graph else "Outlook"
            ),
            "smtp": "server ke email (SMTP)",
            "http": "server ke email provider",
        }[family]
        if len(candidates) != 1:
            # Id pata hi nahi, ya provider/settings me bemel hai:
            # confirm ka jhootha summary kabhi nahi banega.
            return family, None, label, is_graph
        return family, candidates.pop(), label, is_graph

    def _validate_sender_confirmation(
        self, sender_provider: str, sender_from_address: str
    ) -> str:
        """Provider + kaun si id — bhejne se pehle compulsory, aur
        dono server par asal jude provider/id se bandhe hue.

        Provider juda hi na ho (none), ya confirm ki gayi choice
        asal provider/id se na mile, to 409 — token nahi milta,
        jhootha summary nahi banta, mail kabhi nahi jata.
        Wapas asal provider ka imaandaar label summary ke liye.
        """
        family, address, label, is_graph = self._actual_sender()
        if family is None:
            raise _error(
                status.HTTP_409_CONFLICT,
                "EMAIL_PROVIDER_NOT_CONFIGURED",
                "Server par koi email provider juda hi nahi hai, "
                "isliye bhejna confirm nahi ho sakta. "
                "Email bheja nahi gaya.",
            )
        claimed = (sender_provider or "").strip().lower()
        # Asal Graph ko user Outlook bhi bol sakta hai,
        # microsoft_graph bhi. Plain Outlook SMTP ko
        # microsoft_graph bolna jhootha label hai — 409. Baaki har
        # jagah exact asal provider hi chalega.
        accepted = {family}
        if family == "outlook" and is_graph:
            accepted.add("microsoft_graph")
        if claimed not in accepted:
            raise _error(
                status.HTTP_409_CONFLICT,
                "SENDER_PROVIDER_MISMATCH",
                f"Server par {label} juda hai, {sender_provider} se "
                "bhejna confirm nahi ho sakta. Email bheja nahi gaya.",
            )
        if not address or sender_from_address.strip().lower() != address:
            raise _error(
                status.HTTP_409_CONFLICT,
                "SENDER_ADDRESS_MISMATCH",
                "Confirm ki gayi bhejne wali id server par judi id se "
                "nahi milti. Email bheja nahi gaya.",
            )
        return label

    def email_confirm_intent(
        self,
        db: Session,
        user: User,
        draft_id: uuid.UUID,
        *,
        sender_provider: str,
        sender_from_address: str,
    ) -> dict:
        draft = self.get_draft(db, user, draft_id)
        if draft.status == "sent":
            raise _error(
                status.HTTP_409_CONFLICT,
                "EMAIL_ALREADY_SENT",
                "Ye email pehle hi bheja ja chuka hai.",
            )
        provider_label = self._validate_sender_confirmation(
            sender_provider, sender_from_address
        )
        draft.sender_provider = sender_provider
        draft.sender_from_address = sender_from_address
        db.commit()
        db.refresh(draft)
        token, expires = self._issue_token(db, draft)
        return {
            "draft_id": draft.id,
            "recipient_email": draft.recipient_email,
            "sender_provider": sender_provider,
            "sender_from_address": sender_from_address,
            "subject": draft.subject,
            "body_length": len(draft.body_text),
            "content_hash": draft.content_hash,
            "summary": (
                f"{provider_label} se {sender_from_address} id se "
                f"{draft.recipient_email} ko email bhejna hai. "
                f"Subject: {draft.subject}. "
                f"Body {len(draft.body_text)} characters ki hai. Bhejun?"
            ),
            "confirm_token": token,
            "expires_at": expires,
        }

    def send_email(
        self,
        db: Session,
        user: User,
        draft_id: uuid.UUID,
        *,
        confirm_token: str,
        idempotency_key: str,
        sender_provider: str,
        sender_from_address: str,
    ) -> dict:
        draft = self.get_draft(db, user, draft_id)
        replay = self._email_replay(db, user, draft, idempotency_key)
        if replay is not None:
            return replay
        if draft.status == "sent":
            raise _error(
                status.HTTP_409_CONFLICT,
                "EMAIL_ALREADY_SENT",
                "Ye email pehle hi bheja ja chuka hai.",
            )
        if (
            draft.sender_provider != sender_provider
            or (draft.sender_from_address or "").lower()
            != sender_from_address.lower()
        ):
            raise _error(
                status.HTTP_409_CONFLICT,
                "SENDER_CONFIRMATION_REQUIRED",
                "Bhejne se pehle confirm karo: server par jude asal "
                "provider se, kaun si email id se bhejna hai. "
                "Bina is confirm ke email kabhi nahi jayega.",
            )
        self._validate_sender_confirmation(
            sender_provider, sender_from_address
        )
        self._check_gate(draft, confirm_token)
        return self._execute_send(
            db, user, draft, idempotency_key, confirmed_via="api_token"
        )

    def send_email_workflow(
        self,
        db: Session,
        user: User,
        draft_id: uuid.UUID,
        *,
        idempotency_key: str,
    ) -> dict:
        """Workflow confirmation gate ke baad ka raasta. Caller
        (workflow handler) step.confirmed jaanch kar hi yahan aata hai;
        bina user ki haan ye kabhi nahi chalta."""
        draft = self.get_draft(db, user, draft_id)
        replay = self._email_replay(db, user, draft, idempotency_key)
        if replay is not None:
            return replay
        if draft.status == "sent":
            raise _error(
                status.HTTP_409_CONFLICT,
                "EMAIL_ALREADY_SENT",
                "Ye email pehle hi bheja ja chuka hai.",
            )
        if not draft.sender_provider or not draft.sender_from_address:
            raise _error(
                status.HTTP_409_CONFLICT,
                "SENDER_CONFIRMATION_REQUIRED",
                "Bhejne se pehle confirm karo: server par jude asal "
                "provider se, kaun si email id se bhejna hai. "
                "Bina is confirm ke email kabhi nahi jayega.",
            )
        self._validate_sender_confirmation(
            draft.sender_provider, draft.sender_from_address
        )
        return self._execute_send(
            db, user, draft, idempotency_key, confirmed_via="workflow_gate"
        )

    def _email_replay(
        self, db: Session, user: User, draft: EmailDraft, key: str
    ) -> Optional[dict]:
        attempt = db.scalar(
            select(EmailSendAttempt).where(
                EmailSendAttempt.user_id == user.id,
                EmailSendAttempt.idempotency_key == key,
            )
        )
        if attempt is None:
            return None
        if attempt.draft_id != draft.id:
            raise _error(
                status.HTTP_409_CONFLICT,
                "IDEMPOTENCY_CONFLICT",
                "Ye idempotency_key pehle kisi aur email ke liye istemal "
                "ho chuki hai.",
            )
        return self._send_read(attempt, replay=True)

    def _execute_send(
        self,
        db: Session,
        user: User,
        draft: EmailDraft,
        idempotency_key: str,
        *,
        confirmed_via: str,
    ) -> dict:
        self._check_rate_limit(
            db,
            user,
            EmailSendAttempt,
            self.settings.MAX_EMAIL_SENDS_PER_USER_PER_DAY,
            "EMAIL_RATE_LIMITED",
            "Aaj ke email bhejne ki seema poori ho gayi hai. Kal dobara "
            "koshish karo.",
        )
        provider_name = self.email_provider.name
        if provider_name not in (
            "none", "smtp", "http", "gmail", "outlook", "microsoft_graph"
        ):
            provider_name = "http"
        attempt = EmailSendAttempt(
            user_id=user.id,
            draft_id=draft.id,
            idempotency_key=idempotency_key,
            provider=provider_name,
            status="sending",
            confirmed_via=confirmed_via,
        )
        # Token ek baar ka hai: attempt ke saath hi kharch ho gaya.
        draft.confirm_token_hash = None
        draft.confirm_content_hash = None
        draft.confirm_expires_at = None
        db.add(attempt)
        try:
            db.commit()
        except IntegrityError:
            # Race: wahi key dusri request ne pehle le li — purana
            # result hi wapas, dusra email kabhi nahi.
            db.rollback()
            replay = self._email_replay(db, user, draft, idempotency_key)
            if replay is not None:
                return replay
            raise
        db.refresh(attempt)
        db.refresh(draft)

        try:
            result = self.email_provider.send(
                EmailMessage(
                    to_address=draft.recipient_email,
                    subject=draft.subject,
                    body_text=draft.body_text,
                    idempotency_key=idempotency_key,
                )
            )
        except Exception as exc:  # adapter ki anjaani galti: imaandaar fail
            logger.error(
                "email provider raised type=%s", type(exc).__name__
            )
            result = None
        if result is None:
            attempt.status = "failed"
            attempt.error_code = "provider_error"
            attempt.reason = (
                "Email provider me kuch gadbad ho gayi; email bheja gaya "
                "pakka nahi kaha ja sakta."
            )
        elif result.sent:
            attempt.status = "sent"
            attempt.provider_message_id = result.provider_message_id
            # Graph jaise provider id nahi dete; unka imaandaar note
            # record me bhi dikhe, id invent kabhi nahi.
            attempt.reason = result.reason
            draft.status = "sent"
            draft.sent_at = utc_now()
        elif result.provider == "none":
            attempt.status = "not_configured"
            attempt.error_code = result.error_code
            attempt.reason = result.reason
        else:
            attempt.status = "failed"
            attempt.error_code = result.error_code
            attempt.reason = result.reason
        db.add(
            IntegrationAuditEvent(
                user_id=user.id,
                action="email_send",
                outcome=attempt.status,
                target_id=draft.id,
                recipient_masked=mask_email(draft.recipient_email),
                content_hash=draft.content_hash,
                content_length=len(draft.body_text),
                provider=attempt.provider,
                provider_message_id=attempt.provider_message_id,
                error_code=attempt.error_code,
                confirmed_via=confirmed_via,
            )
        )
        db.commit()
        db.refresh(attempt)
        return self._send_read(attempt, replay=False)

    @staticmethod
    def _send_read(attempt: EmailSendAttempt, *, replay: bool) -> dict:
        return {
            "draft_id": attempt.draft_id,
            "attempt_id": attempt.id,
            "sent": attempt.status == "sent",
            "status": attempt.status,
            "provider": attempt.provider,
            "provider_message_id": attempt.provider_message_id,
            "error_code": attempt.error_code,
            "reason": attempt.reason,
            "idempotent_replay": replay,
        }

    # ---- appointment requests ---------------------------------------------
    @staticmethod
    def _validate_appointment_window(start, end) -> None:
        """Naive timezone ya beeta samay — dono 422, andaza kabhi nahi."""
        for value in (start, end):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() is None
            ):
                raise _error(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "APPOINTMENT_TIMEZONE_REQUIRED",
                    "Appointment ka samay timezone ke saath do "
                    "(jaise 2027-01-15T10:00:00+05:30); bina timezone "
                    "ke server andaza nahi lagayega.",
                )
        now = utc_now()
        if start is not None and start <= now:
            raise _error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "APPOINTMENT_IN_PAST",
                "Appointment ka samay beet chuka hai. Aane wala "
                "samay do.",
            )
        if end is not None and end <= now:
            raise _error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "APPOINTMENT_IN_PAST",
                "Appointment ka samay beet chuka hai. Aane wala "
                "samay do.",
            )
        if start is not None and end is not None and end <= start:
            raise _error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "APPOINTMENT_WINDOW_INVALID",
                "Appointment ka ant shuruaat ke baad hona chahiye.",
            )

    def create_appointment(
        self, db: Session, user: User, payload
    ) -> AppointmentRequest:
        self._validate_appointment_window(
            payload.preferred_start, payload.preferred_end
        )
        self._check_rate_limit(
            db,
            user,
            AppointmentRequest,
            self.settings.MAX_APPOINTMENTS_PER_USER_PER_DAY,
            "RATE_LIMITED",
            "Aaj ke appointment request ki seema poori ho gayi.",
        )
        request = AppointmentRequest(
            user_id=user.id,
            provider_name=payload.provider_name,
            reason=payload.reason,
            preferred_start=_aware(payload.preferred_start),
            preferred_end=_aware(payload.preferred_end),
            contact_phone=payload.contact_phone,
            clinic_phone=payload.clinic_phone,
            notes=payload.notes,
            status="requested",
            content_hash="",
        )
        request.content_hash = appointment_content_hash(request)
        db.add(request)
        db.commit()
        db.refresh(request)
        return request

    def get_appointment(
        self, db: Session, user: User, request_id: uuid.UUID
    ) -> AppointmentRequest:
        request = db.scalar(
            select(AppointmentRequest).where(
                AppointmentRequest.id == request_id,
                AppointmentRequest.user_id == user.id,
            )
        )
        if request is None:
            raise _not_found("APPOINTMENT_REQUEST")
        return request

    def list_appointments(
        self, db: Session, user: User, *, limit: int = 50
    ) -> list[AppointmentRequest]:
        return list(
            db.scalars(
                select(AppointmentRequest)
                .where(AppointmentRequest.user_id == user.id)
                .order_by(
                    AppointmentRequest.created_at.desc(),
                    AppointmentRequest.id.desc(),
                )
                .limit(limit)
            ).all()
        )

    def appointment_confirm_intent(
        self, db: Session, user: User, request_id: uuid.UUID
    ) -> dict:
        request = self.get_appointment(db, user, request_id)
        if request.status == "booked":
            raise _error(
                status.HTTP_409_CONFLICT,
                "APPOINTMENT_ALREADY_BOOKED",
                "Ye appointment pehle hi book ho chuka hai.",
            )
        self._validate_appointment_window(
            _aware(request.preferred_start), _aware(request.preferred_end)
        )
        token, expires = self._issue_token(db, request)
        when = (
            request.preferred_start.isoformat()
            if request.preferred_start
            else "pasand ka samay nahi diya"
        )
        return {
            "appointment_request_id": request.id,
            "provider_name": request.provider_name,
            "preferred_start": request.preferred_start,
            "preferred_end": request.preferred_end,
            "content_hash": request.content_hash,
            "summary": (
                f"{request.provider_name} ke paas appointment book karna "
                f"hai. Pasand ka samay: {when}. Book karun?"
            ),
            "confirm_token": token,
            "expires_at": expires,
        }

    def book_appointment(
        self,
        db: Session,
        user: User,
        request_id: uuid.UUID,
        *,
        confirm_token: str,
        idempotency_key: str,
    ) -> dict:
        request = self.get_appointment(db, user, request_id)
        replay = self._booking_replay(db, user, request, idempotency_key)
        if replay is not None:
            return replay
        if request.status == "booked":
            raise _error(
                status.HTTP_409_CONFLICT,
                "APPOINTMENT_ALREADY_BOOKED",
                "Ye appointment pehle hi book ho chuka hai.",
            )
        self._validate_appointment_window(
            _aware(request.preferred_start), _aware(request.preferred_end)
        )
        self._check_gate(request, confirm_token)
        return self._execute_book(
            db, user, request, idempotency_key, confirmed_via="api_token"
        )

    def book_appointment_workflow(
        self,
        db: Session,
        user: User,
        request_id: uuid.UUID,
        *,
        idempotency_key: str,
    ) -> dict:
        """Workflow confirmation gate ke baad ka raasta (handler
        step.confirmed jaanchta hai)."""
        request = self.get_appointment(db, user, request_id)
        replay = self._booking_replay(db, user, request, idempotency_key)
        if replay is not None:
            return replay
        if request.status == "booked":
            raise _error(
                status.HTTP_409_CONFLICT,
                "APPOINTMENT_ALREADY_BOOKED",
                "Ye appointment pehle hi book ho chuka hai.",
            )
        self._validate_appointment_window(
            _aware(request.preferred_start), _aware(request.preferred_end)
        )
        return self._execute_book(
            db, user, request, idempotency_key, confirmed_via="workflow_gate"
        )

    def _booking_replay(
        self, db: Session, user: User, request: AppointmentRequest, key: str
    ) -> Optional[dict]:
        attempt = db.scalar(
            select(BookingAttempt).where(
                BookingAttempt.user_id == user.id,
                BookingAttempt.idempotency_key == key,
            )
        )
        if attempt is None:
            return None
        if attempt.appointment_request_id != request.id:
            raise _error(
                status.HTTP_409_CONFLICT,
                "IDEMPOTENCY_CONFLICT",
                "Ye idempotency_key pehle kisi aur booking ke liye istemal "
                "ho chuki hai.",
            )
        return self._book_read(attempt, request, replay=True)

    def _execute_book(
        self,
        db: Session,
        user: User,
        request: AppointmentRequest,
        idempotency_key: str,
        *,
        confirmed_via: str,
    ) -> dict:
        self._check_rate_limit(
            db,
            user,
            BookingAttempt,
            self.settings.MAX_BOOKINGS_PER_USER_PER_DAY,
            "BOOKING_RATE_LIMITED",
            "Aaj ki booking ki seema poori ho gayi hai. Kal dobara "
            "koshish karo.",
        )
        provider_name = self.booking_provider.name
        if provider_name not in ("none", "http"):
            provider_name = "http"
        attempt = BookingAttempt(
            user_id=user.id,
            appointment_request_id=request.id,
            idempotency_key=idempotency_key,
            provider=provider_name,
            status="booking",
            confirmed_via=confirmed_via,
        )
        request.confirm_token_hash = None
        request.confirm_content_hash = None
        request.confirm_expires_at = None
        db.add(attempt)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            replay = self._booking_replay(db, user, request, idempotency_key)
            if replay is not None:
                return replay
            raise
        db.refresh(attempt)
        db.refresh(request)

        try:
            result = self.booking_provider.book(
                BookingRequestData(
                    provider_name=request.provider_name,
                    reason=request.reason,
                    preferred_start=_aware(request.preferred_start),
                    preferred_end=_aware(request.preferred_end),
                    contact_phone=request.contact_phone,
                    notes=request.notes,
                    idempotency_key=idempotency_key,
                )
            )
        except Exception as exc:
            logger.error(
                "booking provider raised type=%s", type(exc).__name__
            )
            result = None
        if result is None:
            attempt.status = "failed"
            attempt.error_code = "provider_error"
            attempt.reason = (
                "Booking provider me kuch gadbad ho gayi; appointment "
                "book hua pakka nahi kaha ja sakta."
            )
        elif result.booked:
            attempt.status = "booked"
            attempt.confirmation_id = result.confirmation_id
            attempt.slot_start = _aware(result.slot_start)
            attempt.slot_end = _aware(result.slot_end)
            request.status = "booked"
            request.confirmation_id = result.confirmation_id
            request.slot_start = _aware(result.slot_start)
            request.slot_end = _aware(result.slot_end)
            request.booked_at = utc_now()
        elif result.provider == "none":
            attempt.status = "not_configured"
            attempt.error_code = result.error_code
            attempt.reason = result.reason
        else:
            attempt.status = "failed"
            attempt.error_code = result.error_code
            attempt.reason = result.reason
        db.add(
            IntegrationAuditEvent(
                user_id=user.id,
                action="appointment_book",
                outcome=attempt.status,
                target_id=request.id,
                recipient_masked=mask_phone(
                    request.contact_phone or request.clinic_phone
                ),
                content_hash=request.content_hash,
                content_length=len(appointment_canonical(request)),
                provider=attempt.provider,
                provider_message_id=attempt.confirmation_id,
                error_code=attempt.error_code,
                confirmed_via=confirmed_via,
            )
        )
        db.commit()
        db.refresh(attempt)
        db.refresh(request)
        return self._book_read(attempt, request, replay=False)

    @staticmethod
    def _book_read(
        attempt: BookingAttempt, request: AppointmentRequest, *, replay: bool
    ) -> dict:
        booked = attempt.status == "booked"
        next_step = None
        if not booked:
            if request.clinic_phone:
                next_step = (
                    f"{request.provider_name} ko is number par call karke "
                    f"appointment book kar lo: {request.clinic_phone}"
                )
            else:
                next_step = (
                    f"{request.provider_name} ko seedha call karke "
                    "appointment book kar lo; mere paas unka number nahi hai."
                )
        return {
            "appointment_request_id": attempt.appointment_request_id,
            "attempt_id": attempt.id,
            "booked": booked,
            "status": attempt.status,
            "provider": attempt.provider,
            "confirmation_id": attempt.confirmation_id,
            "slot_start": attempt.slot_start,
            "slot_end": attempt.slot_end,
            "error_code": attempt.error_code,
            "reason": attempt.reason,
            "next_step": next_step,
            "idempotent_replay": replay,
        }

    # ---- gate / rate limit --------------------------------------------------
    def _issue_token(self, db: Session, row) -> tuple[str, datetime]:
        token = secrets.token_urlsafe(32)
        expires = utc_now() + timedelta(
            minutes=self.settings.INTEGRATION_CONFIRM_TOKEN_TTL_MINUTES
        )
        row.confirm_token_hash = hashlib.sha256(token.encode()).hexdigest()
        row.confirm_content_hash = row.content_hash
        row.confirm_expires_at = expires
        db.commit()
        db.refresh(row)
        return token, expires

    @staticmethod
    def _check_gate(row, confirm_token: str) -> None:
        """Bina sahi, taaza, isi content se bandha token — 409.
        Provider tak baat pahunchti hi nahi."""
        provided = hashlib.sha256((confirm_token or "").encode()).hexdigest()
        expires = _aware(row.confirm_expires_at)
        if (
            not row.confirm_token_hash
            or not hmac.compare_digest(provided, row.confirm_token_hash)
            or row.confirm_content_hash != row.content_hash
            or expires is None
            or expires <= utc_now()
        ):
            raise _error(
                status.HTTP_409_CONFLICT,
                "CONFIRMATION_REQUIRED",
                "Bhejne/book karne se pehle confirm-intent par summary "
                "dekh kar haan kaho; bina confirmation ye nahi hoga.",
            )

    @staticmethod
    def _check_rate_limit(
        db: Session, user: User, model, cap: int, code: str, message: str
    ) -> None:
        day_start = datetime.combine(
            utc_now().date(), time.min, tzinfo=timezone.utc
        )
        count = db.scalar(
            select(func.count())
            .select_from(model)
            .where(model.user_id == user.id, model.created_at >= day_start)
        )
        if (count or 0) >= cap:
            raise _error(status.HTTP_429_TOO_MANY_REQUESTS, code, message)
