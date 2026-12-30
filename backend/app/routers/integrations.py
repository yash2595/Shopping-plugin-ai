"""Integrations API: email draft/send aur appointment request/book.

Sab auth zaroori, owner-scoped (dusre user ka draft/request 404).
Bhejna/book karna do-step confirmation gate se hai: pehle
confirm-intent (summary + hash + ek-baar token), phir token +
idempotency_key ke saath send/book. Bina gate 409. Provider juda na
ho to imaandaar stub: sent/booked false, wajah saaf.
"""

import uuid
from typing import List

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, get_integration_service
from app.models.user import User
from app.schemas.integration import (
    AppointmentBookRead,
    AppointmentBookRequest,
    AppointmentConfirmIntentRead,
    AppointmentRequestCreate,
    AppointmentRequestRead,
    EmailConfirmIntentRead,
    EmailDraftCreate,
    EmailDraftRead,
    EmailSendRead,
    EmailSendRequest,
    EmailSenderConfirmation,
)
from app.services.integration_service import IntegrationService

router = APIRouter(tags=["integrations"])


def _draft_read(draft) -> EmailDraftRead:
    return EmailDraftRead(
        id=draft.id,
        recipient_email=draft.recipient_email,
        subject=draft.subject,
        body_text=draft.body_text,
        status=draft.status,
        sender_provider=draft.sender_provider,
        sender_from_address=draft.sender_from_address,
        content_hash=draft.content_hash,
        sent_at=draft.sent_at,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
    )


def _appointment_read(request) -> AppointmentRequestRead:
    return AppointmentRequestRead(
        id=request.id,
        provider_name=request.provider_name,
        reason=request.reason,
        preferred_start=request.preferred_start,
        preferred_end=request.preferred_end,
        contact_phone=request.contact_phone,
        clinic_phone=request.clinic_phone,
        notes=request.notes,
        status=request.status,
        content_hash=request.content_hash,
        confirmation_id=request.confirmation_id,
        slot_start=request.slot_start,
        slot_end=request.slot_end,
        booked_at=request.booked_at,
        created_at=request.created_at,
        updated_at=request.updated_at,
    )


@router.post("/v1/email-drafts", response_model=EmailDraftRead)
def create_email_draft(
    payload: EmailDraftCreate,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Email draft banao. Draft banana bhejna nahi hai — bhejna
    confirm-intent + send wale do-step gate se hi hoga."""
    draft = service.create_draft(db, current_user, payload)
    response.status_code = status.HTTP_201_CREATED
    return _draft_read(draft)


@router.get("/v1/email-drafts", response_model=List[EmailDraftRead])
def list_email_drafts(
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Apne email drafts, naye pehle. Dusre user ke kabhi nahi."""
    return [
        _draft_read(d)
        for d in service.list_drafts(db, current_user, limit=limit)
    ]


@router.get("/v1/email-drafts/{draft_id}", response_model=EmailDraftRead)
def get_email_draft(
    draft_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    return _draft_read(service.get_draft(db, current_user, draft_id))


@router.post(
    "/v1/email-drafts/{draft_id}/confirm-intent",
    response_model=EmailConfirmIntentRead,
)
def email_confirm_intent(
    draft_id: uuid.UUID,
    payload: EmailSenderConfirmation,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Bhejne ka pehla step: summary + content hash dikhao, user ki
    haan ke liye ek-baar confirm_token lo (samay-seema ke saath)."""
    return service.email_confirm_intent(
        db,
        current_user,
        draft_id,
        sender_provider=payload.sender_provider,
        sender_from_address=payload.sender_from_address,
    )


@router.post("/v1/email-drafts/{draft_id}/send", response_model=EmailSendRead)
def send_email(
    draft_id: uuid.UUID,
    payload: EmailSendRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Dusra step: confirm_token + idempotency_key ke saath bhejo.
    Bina sahi gate 409 CONFIRMATION_REQUIRED. Wahi idempotency_key
    dobara aaye to purana result wapas, dusra email nahi jayega.
    Provider juda na ho to sent=false, wajah saaf."""
    return service.send_email(
        db,
        current_user,
        draft_id,
        confirm_token=payload.confirm_token,
        idempotency_key=payload.idempotency_key,
        sender_provider=payload.sender_provider,
        sender_from_address=payload.sender_from_address,
    )


@router.post(
    "/v1/appointment-requests", response_model=AppointmentRequestRead
)
def create_appointment_request(
    payload: AppointmentRequestCreate,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Appointment request banao. Request banana booking nahi hai —
    book karna confirm-intent + book wale do-step gate se hi hoga.
    clinic_phone user ka diya number hai; booking na ho to next step
    me wahi dikhega, invent kabhi nahi."""
    request = service.create_appointment(db, current_user, payload)
    response.status_code = status.HTTP_201_CREATED
    return _appointment_read(request)


@router.get(
    "/v1/appointment-requests", response_model=List[AppointmentRequestRead]
)
def list_appointment_requests(
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Apni appointment requests, nayi pehle."""
    return [
        _appointment_read(r)
        for r in service.list_appointments(db, current_user, limit=limit)
    ]


@router.get(
    "/v1/appointment-requests/{request_id}",
    response_model=AppointmentRequestRead,
)
def get_appointment_request(
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    return _appointment_read(
        service.get_appointment(db, current_user, request_id)
    )


@router.post(
    "/v1/appointment-requests/{request_id}/confirm-intent",
    response_model=AppointmentConfirmIntentRead,
)
def appointment_confirm_intent(
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Booking ka pehla step: summary + content hash + ek-baar token."""
    return service.appointment_confirm_intent(db, current_user, request_id)


@router.post(
    "/v1/appointment-requests/{request_id}/book",
    response_model=AppointmentBookRead,
)
def book_appointment(
    request_id: uuid.UUID,
    payload: AppointmentBookRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: IntegrationService = Depends(get_integration_service),
):
    """Dusra step: confirm_token + idempotency_key ke saath book karo.
    Bina gate 409. Confirmation/slot sirf provider ke asal jawab se;
    provider juda na ho to booked=false, wajah + next step saaf."""
    return service.book_appointment(
        db,
        current_user,
        request_id,
        confirm_token=payload.confirm_token,
        idempotency_key=payload.idempotency_key,
    )
