import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_calendar_service, get_current_user
from app.models.user import User
from app.schemas.calendar import (
    BillCreate,
    BillList,
    BillRead,
    BillUpdate,
    ConfirmBody,
    DeletedRead,
)
from app.services.calendar_service import CalendarService

router = APIRouter(prefix="/v1/bills", tags=["bills"])


def _raise(err: str):
    if err == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Bill not found"
        )
    if err == "confirmation_required":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "confirmation_required",
                "message": "Pehle confirm karo: confirmed=true bhejo.",
            },
        )
    if err == "already_paid":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "already_paid",
                "message": "Ye bill pehle se paid mark hai; dohra mark-paid nahi hoga. Galti lagi ho to due tareekh jaanch lo.",
            },
        )
    if err == "BILL_LIMIT_REACHED":
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "BILL_LIMIT_REACHED",
                "message": "Pending bill limit reached.",
            },
        )
    if err == "BILL_DUE_IN_PAST":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "BILL_DUE_IN_PAST", "message": "Bill ki due tareekh beet chuki hai. Aaj ya aane wali tareekh do."},
        )
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err)


@router.post("", response_model=BillRead, status_code=status.HTTP_201_CREATED)
def create_bill(
    data: BillCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Bill/recharge record. Asli payment yahan kabhi nahi hota."""
    bill, err = service.create_bill(db, current_user, data)
    if err:
        _raise(err)
    return bill


@router.get("", response_model=BillList)
def list_bills(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Sirf apne bills; pending pehle, due tareekh ke kram me."""
    return {"bills": service.list_bills(db, current_user)}


@router.patch("/{id}", response_model=BillRead)
def update_bill(
    id: uuid.UUID,
    data: BillUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Naam/rakam/due tareekh/recurrence/note badlo. Dusre ka 404."""
    bill, err = service.update_bill(db, current_user, id, data)
    if err:
        _raise(err)
    return bill


@router.post("/{id}/mark-paid", response_model=BillRead)
def mark_paid(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Bhar diya record karo, sirf confirmed=true par.

    Recurring ho to due_date agle cycle par badh jati hai aur
    status pending rehta hai; one-time ho to status paid.
    """
    bill, err = service.mark_paid(
        db, current_user, id, confirmed=data.confirmed
    )
    if err:
        _raise(err)
    return bill


@router.post("/{id}/delete", response_model=DeletedRead)
def delete_bill(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CalendarService = Depends(get_calendar_service),
):
    """Delete sirf confirmed=true par; warna 409, kuch nahi mitta."""
    deleted_id, err = service.delete_bill(
        db, current_user, id, confirmed=data.confirmed
    )
    if err:
        _raise(err)
    return {"deleted": True, "id": deleted_id}
