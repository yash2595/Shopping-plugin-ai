import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_calendar_service, get_current_user
from app.models.user import User
from app.schemas.calendar import (
    ConfirmBody,
    DeletedRead,
    ReminderCreate,
    ReminderList,
    ReminderRead,
    ReminderUpdate,
)
from app.services.calendar_service import CalendarService

router = APIRouter(prefix="/v1/reminders", tags=["reminders"])


def _raise(err: str):
    if err == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found",
        )
    if err == "confirmation_required":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "confirmation_required",
                "message": "Pehle confirm karo: confirmed=true bhejo.",
            },
        )
    if err == "REMINDER_LIMIT_REACHED":
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "REMINDER_LIMIT_REACHED",
                "message": "Active reminder limit reached. Ek band karo pehle.",
            },
        )
    if err in ("REMINDER_IN_PAST", "REMINDER_TIMEZONE_REQUIRED"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": err, "message": "Reminder ka samay timezone ke saath aane wala do (beeta samay nahi chalega)."},
        )
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail=err
    )


@router.post(
    "", response_model=ReminderRead, status_code=status.HTTP_201_CREATED
)
def create_reminder(
    data: ReminderCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Naya reminder. remind_at timezone-aware ISO zaroori hai."""
    reminder, err = service.create_reminder(db, current_user, data)
    if err:
        _raise(err)
    return reminder


@router.get("", response_model=ReminderList)
def list_reminders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Sirf apne reminders; active pehle, samay ke kram me."""
    return {"reminders": service.list_reminders(db, current_user)}


@router.patch("/{id}", response_model=ReminderRead)
def update_reminder(
    id: uuid.UUID,
    data: ReminderUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Title/samay/recurrence/note/status badlo. Dusre ka 404."""
    reminder, err = service.update_reminder(db, current_user, id, data)
    if err:
        _raise(err)
    return reminder


@router.post("/{id}/delete", response_model=DeletedRead)
def delete_reminder(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Delete sirf confirmed=true par; warna 409, kuch nahi mitta."""
    deleted_id, err = service.delete_reminder(
        db, current_user, id, confirmed=data.confirmed
    )
    if err:
        _raise(err)
    return {"deleted": True, "id": deleted_id}
