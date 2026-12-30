"""Travel (yatra) routes: /v1/travel/plans.

Har raasta authenticated + owner-scoped hai: bina auth 401, dusre
ka plan 404. Khatarnak kadam (create/select/reminder-link/
expense-note/cancel) bina confirmed=true ke 409 hai. Booking-
attempt bina sahi ek-baar token ke 409 hai; sahi token par bhi
booked=false, status=not_configured — asal booking/payment juda
hi nahi hai.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, get_travel_service
from app.models.user import User
from app.schemas.calendar import ConfirmBody
from app.schemas.travel import (
    BookingAttemptBody,
    BookingAttemptRead,
    BookingIntentRead,
    ExpenseNoteRead,
    ReminderLinkRead,
    TravelCompareRead,
    TravelOptionsCreate,
    TravelPlanCreate,
    TravelPlanList,
    TravelPlanRead,
    TravelSelectBody,
)
from app.services.travel_service import TravelService

router = APIRouter(prefix="/v1/travel/plans", tags=["travel"])

_ERRORS = {
    "confirmation_required": (
        status.HTTP_409_CONFLICT,
        "Pehle confirm karo: confirmed=true bhejo, ya booking ke "
        "liye sahi ek-baar ka confirm token bhejo.",
    ),
    "plan_cancelled": (
        status.HTTP_409_CONFLICT,
        "Ye travel plan cancel ho chuka hai; is par aage kaam "
        "nahi hoga.",
    ),
    "no_selected_option": (
        status.HTTP_409_CONFLICT,
        "Pehle koi option chuno (select), phir ye kadam hoga.",
    ),
    "options_limit_reached": (
        status.HTTP_409_CONFLICT,
        "Ek plan me adhiktam 30 options rahenge; isse zyada "
        "nahi judega.",
    ),
    "reminder_time_past": (
        status.HTTP_409_CONFLICT,
        "Yatra ka reminder pal beet chuka hai; beete samay ka "
        "reminder nahi banega.",
    ),
    "travel_date_in_past": (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "travel_date ateet me nahi ho sakti; aane wali tareekh do.",
    ),
    "invalid_option_index": (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "option_index kisi maujooda option ki taraf ishara nahi "
        "karta.",
    ),
    "TRAVEL_PLAN_LIMIT_REACHED": (
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Active travel plan limit reached. Ek cancel karo pehle.",
    ),
    "REMINDER_LIMIT_REACHED": (
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Active reminder limit reached. Ek band karo pehle.",
    ),
    "BILL_LIMIT_REACHED": (
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Pending bill limit reached.",
    ),
}


def _raise(err: str):
    if err == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Travel plan not found",
        )
    if err in _ERRORS:
        code, message = _ERRORS[err]
        raise HTTPException(
            status_code=code,
            detail={"code": err, "message": message},
        )
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail=err
    )


@router.post(
    "", response_model=TravelPlanRead, status_code=status.HTTP_201_CREATED
)
def create_plan(
    data: TravelPlanCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Naya travel plan. confirmed=true zaroori; ateet ki tareekh 422."""
    plan, err = service.create_plan(db, current_user, data)
    if err:
        _raise(err)
    return plan


@router.get("", response_model=TravelPlanList)
def list_plans(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Sirf apne plans; cancel hue aakhir me, tareekh ke kram me."""
    return {"plans": service.list_plans(db, current_user)}


@router.get("/{id}", response_model=TravelPlanRead)
def get_plan(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Ek plan ka poora haal. Dusre ka 404."""
    plan, err = service.get_plan(db, current_user, id)
    if err:
        _raise(err)
    return plan


@router.post("/{id}/options", response_model=TravelPlanRead)
def add_options(
    id: uuid.UUID,
    data: TravelOptionsCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Frontend capture ke options jodo (append, kul adhiktam 30).

    Duplicate hatt ta hai; source_url sirf https; keemat/rating
    seema ke bahar 422. Jo capture me nahi tha woh null rehta hai.
    """
    plan, err = service.add_options(db, current_user, id, data)
    if err:
        _raise(err)
    return plan


@router.get("/{id}/compare", response_model=TravelCompareRead)
def compare_options(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Sasta/tez/aaramdayak salah wajah ke saath; budget bahar alag.

    Jis mulya ka capture data nahi, uski salah null hai — keemat/
    rating/samaya invent kabhi nahi hota.
    """
    result, err = service.compare(db, current_user, id)
    if err:
        _raise(err)
    return result


@router.post("/{id}/select", response_model=TravelPlanRead)
def select_option(
    id: uuid.UUID,
    data: TravelSelectBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Option chuno (index se). confirmed=true zaroori, warna 409."""
    plan, err = service.select_option(
        db,
        current_user,
        id,
        option_index=data.option_index,
        confirmed=data.confirmed,
    )
    if err:
        _raise(err)
    return plan


@router.post("/{id}/booking-intent", response_model=BookingIntentRead)
def booking_intent(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Booking summary + ek-baar ka confirm token (hash hi store).

    Chuna option zaroori hai. Asal booking/payment juda nahi hai;
    summary me ye seema saaf likhi aati hai.
    """
    result, err = service.booking_intent(db, current_user, id)
    if err:
        _raise(err)
    return result


@router.post("/{id}/booking-attempt", response_model=BookingAttemptRead)
def booking_attempt(
    id: uuid.UUID,
    data: BookingAttemptBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Confirmation gate: bina/galat/expired/dobara token 409.

    Sahi token par bhi booked=false, status=not_configured —
    provider juda hi nahi, payment ka raasta band hai.
    """
    result, err = service.booking_attempt(
        db, current_user, id, confirm_token=data.confirm_token
    )
    if err:
        _raise(err)
    return result


@router.post("/{id}/reminder-link", response_model=ReminderLinkRead)
def reminder_link(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Yatra se pehle ka asal Reminder banao; ek plan ka ek hi.

    confirmed=true zaroori. Dobara bulane par wahi reminder
    created=false ke saath wapas aata hai, duplicate nahi banta.
    """
    result, err = service.reminder_link(
        db, current_user, id, confirmed=data.confirmed
    )
    if err:
        _raise(err)
    return result


@router.post("/{id}/expense-note", response_model=ExpenseNoteRead)
def expense_note(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Kharch note ke roop me asal Bill record; ek plan ka ek hi.

    confirmed=true aur chuna option zaroori. Rakam sirf chune
    option ki asal keemat; na ho to null — invent nahi.
    """
    result, err = service.expense_note(
        db, current_user, id, confirmed=data.confirmed
    )
    if err:
        _raise(err)
    return result


@router.post("/{id}/cancel", response_model=TravelPlanRead)
def cancel_plan(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TravelService = Depends(get_travel_service),
):
    """Plan cancel karo, sirf confirmed=true par; warna 409."""
    plan, err = service.cancel_plan(
        db, current_user, id, confirmed=data.confirmed
    )
    if err:
        _raise(err)
    return plan
