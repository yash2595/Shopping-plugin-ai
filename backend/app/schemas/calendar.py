"""Reminder + bill API contract (frontend isi par ban raha hai).

Samay hamesha timezone-aware ISO hai; bina timezone wala samay
422 hai — server andaza nahi lagata ki kaunsi ghadi boli gayi.
Delete/mark-paid par ``confirmed`` sirf asal JSON ``true`` chalega
(StrictBool); na ho ya false ho to kuch badalta nahi.
"""

import decimal
import uuid
from datetime import date, datetime
from typing import List, Literal, Optional

from pydantic import Field, StrictBool, field_validator

from app.schemas.common import BaseSchema

ReminderRecurrence = Literal["none", "daily", "weekly", "monthly"]
ReminderStatus = Literal["active", "done", "cancelled"]
BillKind = Literal["bill", "recharge"]
BillRecurrence = Literal["none", "monthly", "weekly"]
BillStatus = Literal["pending", "paid"]


def _clean_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("khaali nahi ho sakta")
    return cleaned


def _clean_note(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and (
        value.tzinfo is None or value.utcoffset() is None
    ):
        raise ValueError("remind_at timezone-aware ISO hona chahiye")
    return value


class ReminderCreate(BaseSchema):
    title: str = Field(min_length=1, max_length=200)
    remind_at: datetime
    recurrence: ReminderRecurrence = "none"
    note: Optional[str] = Field(default=None, max_length=1000)

    _title = field_validator("title")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _note = field_validator("note")(
        classmethod(lambda cls, v: _clean_note(v))
    )
    _remind_at = field_validator("remind_at")(
        classmethod(lambda cls, v: _aware(v))
    )


class ReminderUpdate(BaseSchema):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    remind_at: Optional[datetime] = None
    recurrence: Optional[ReminderRecurrence] = None
    note: Optional[str] = Field(default=None, max_length=1000)
    status: Optional[ReminderStatus] = None

    _title = field_validator("title")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _note = field_validator("note")(
        classmethod(lambda cls, v: _clean_note(v))
    )
    _remind_at = field_validator("remind_at")(
        classmethod(lambda cls, v: _aware(v))
    )


class ReminderRead(BaseSchema):
    id: uuid.UUID
    title: str
    remind_at: datetime
    recurrence: ReminderRecurrence
    note: Optional[str] = None
    status: ReminderStatus
    next_remind_at: Optional[datetime] = None
    created_at: datetime


class ReminderList(BaseSchema):
    reminders: List[ReminderRead]


class BillCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=200)
    kind: BillKind
    amount_inr: Optional[decimal.Decimal] = Field(
        default=None, max_digits=12, decimal_places=2, gt=0,
        allow_inf_nan=False,
    )
    due_date: date
    recurrence: BillRecurrence = "none"
    note: Optional[str] = Field(default=None, max_length=1000)

    _name = field_validator("name")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _note = field_validator("note")(
        classmethod(lambda cls, v: _clean_note(v))
    )


class BillUpdate(BaseSchema):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    amount_inr: Optional[decimal.Decimal] = Field(
        default=None, max_digits=12, decimal_places=2, gt=0,
        allow_inf_nan=False,
    )
    due_date: Optional[date] = None
    recurrence: Optional[BillRecurrence] = None
    note: Optional[str] = Field(default=None, max_length=1000)

    _name = field_validator("name")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _note = field_validator("note")(
        classmethod(lambda cls, v: _clean_note(v))
    )


class BillRead(BaseSchema):
    id: uuid.UUID
    name: str
    kind: BillKind
    # JSON number ya null; Decimal ko number me badal kar dete hain.
    amount_inr: Optional[float] = Field(default=None, gt=0)
    due_date: date
    recurrence: BillRecurrence
    note: Optional[str] = None
    status: BillStatus
    created_at: datetime

    @field_validator("amount_inr", mode="before")
    @classmethod
    def _amount_number(cls, value):
        if isinstance(value, decimal.Decimal):
            return float(value)
        return value


class BillList(BaseSchema):
    bills: List[BillRead]


class ConfirmBody(BaseSchema):
    """Khatarnak kadam ka gate: confirmed asal true ho tabhi aage."""

    confirmed: StrictBool = False


class DeletedRead(BaseSchema):
    deleted: bool = True
    id: uuid.UUID
