"""Travel (yatra) API contract — frontend isi par ban raha hai.

Pakke niyam:
- Option shape: {name, mode, departure_text, arrival_text,
  duration_minutes, price_inr, rating, source_url, source_text}.
  Sirf name/mode zaroori hain; baaki jo capture me nahi tha woh
  null rehta hai — server keemat/rating/samaya invent nahi karta.
- ``confirmed`` sirf asal JSON ``true`` chalega (StrictBool); na ho
  ya false ho to khatarnak kadam 409 par rukta hai, kuch badalta
  nahi.
- Capture text sanitize hota hai: control character aur ``< >``
  hatte hain, whitespace simat ta hai. ``source_url`` sirf https,
  bina userinfo ke.
- Booking/payment asal me hota hi nahi: booking-intent summary +
  ek-baar ka confirm token deta hai, booking-attempt sahi token par
  bhi imaandaar ``booked=false, status=not_configured`` deta hai.
"""

import decimal
import re
import uuid
from datetime import date, datetime
from typing import List, Literal, Optional
from urllib.parse import urlsplit

from pydantic import (
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from app.schemas.common import BaseSchema

TravelMode = Literal["train", "flight", "hotel"]
TravelStatus = Literal["draft", "options_ready", "selected", "cancelled"]

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def clean_text(value: Optional[str]) -> Optional[str]:
    """Capture text sanitize: control/angle bracket hatao, simeto."""
    if value is None:
        return None
    cleaned = _CONTROL_RE.sub(" ", value).replace("<", "").replace(">", "")
    cleaned = " ".join(cleaned.split())
    return cleaned or None


def _required_text(value: str) -> str:
    cleaned = clean_text(value)
    if not cleaned:
        raise ValueError("khaali nahi ho sakta")
    return cleaned


def _https_url(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    if any(ch.isspace() for ch in candidate) or _CONTROL_RE.search(candidate):
        raise ValueError("source_url sahi https URL hona chahiye")
    parsed = urlsplit(candidate)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("source_url sirf https hoga, bina userinfo ke")
    return candidate


def _money_field():
    return Field(
        default=None,
        max_digits=12,
        decimal_places=2,
        gt=0,
        allow_inf_nan=False,
    )


class TravelPlanCreate(BaseSchema):
    mode: TravelMode
    origin: Optional[str] = Field(default=None, max_length=120)
    destination: str = Field(min_length=1, max_length=120)
    travel_date: date
    return_date: Optional[date] = None
    travellers: StrictInt = Field(default=1, ge=1, le=20)
    nights: Optional[StrictInt] = Field(default=None, ge=1, le=60)
    budget_inr: Optional[decimal.Decimal] = _money_field()
    confirmed: StrictBool = False

    _origin = field_validator("origin")(
        classmethod(lambda cls, v: clean_text(v))
    )
    _destination = field_validator("destination")(
        classmethod(lambda cls, v: _required_text(v))
    )

    @model_validator(mode="after")
    def _slots_sane(self):
        # Train/flight bina origin ke adhura hai; hotel me origin
        # zaroori nahi (sheher hi destination hai).
        if self.mode != "hotel" and not self.origin:
            raise ValueError("train/flight ke liye origin zaroori hai")
        if (
            self.return_date is not None
            and self.return_date < self.travel_date
        ):
            raise ValueError("return_date travel_date se pehle nahi ho sakti")
        return self


class TravelOptionIn(BaseSchema):
    """Frontend capture ka ek option; jo nahi dikha woh null."""

    name: str = Field(min_length=1, max_length=200)
    mode: TravelMode
    departure_text: Optional[str] = Field(default=None, max_length=120)
    arrival_text: Optional[str] = Field(default=None, max_length=120)
    duration_minutes: Optional[StrictInt] = Field(
        default=None, ge=1, le=10080
    )
    price_inr: Optional[decimal.Decimal] = _money_field()
    rating: Optional[float] = Field(
        default=None, ge=0, le=5, allow_inf_nan=False
    )
    source_url: Optional[str] = Field(default=None, max_length=2048)
    source_text: Optional[str] = Field(default=None, max_length=500)

    _name = field_validator("name")(
        classmethod(lambda cls, v: _required_text(v))
    )
    _texts = field_validator(
        "departure_text", "arrival_text", "source_text"
    )(classmethod(lambda cls, v: clean_text(v)))
    _url = field_validator("source_url")(
        classmethod(lambda cls, v: _https_url(v))
    )


class TravelOptionsCreate(BaseSchema):
    """Capture hue options jodo (append); kul adhiktam 30 rahenge."""

    options: List[TravelOptionIn] = Field(min_length=1, max_length=30)


class TravelOptionRead(BaseSchema):
    name: str
    mode: TravelMode
    departure_text: Optional[str] = None
    arrival_text: Optional[str] = None
    duration_minutes: Optional[int] = None
    # JSON number ya null; jo capture me nahi tha woh null hi hai.
    price_inr: Optional[float] = Field(default=None, gt=0)
    rating: Optional[float] = Field(default=None, ge=0, le=5)
    source_url: Optional[str] = None
    source_text: Optional[str] = None

    @field_validator("price_inr", mode="before")
    @classmethod
    def _price_number(cls, value):
        if isinstance(value, decimal.Decimal):
            return float(value)
        return value


class TravelPlanRead(BaseSchema):
    id: uuid.UUID
    mode: TravelMode
    origin: Optional[str] = None
    destination: str
    travel_date: date
    return_date: Optional[date] = None
    travellers: int
    nights: Optional[int] = None
    budget_inr: Optional[float] = Field(default=None, gt=0)
    status: TravelStatus
    options: List[TravelOptionRead] = Field(default_factory=list)
    selected_option: Optional[TravelOptionRead] = None
    reminder_id: Optional[uuid.UUID] = None
    bill_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime

    @field_validator("budget_inr", mode="before")
    @classmethod
    def _budget_number(cls, value):
        if isinstance(value, decimal.Decimal):
            return float(value)
        return value


class TravelPlanList(BaseSchema):
    plans: List[TravelPlanRead]


class TravelSelectBody(BaseSchema):
    option_index: StrictInt = Field(ge=0, le=29)
    confirmed: StrictBool = False


class CompareOption(BaseSchema):
    index: int
    option: TravelOptionRead
    # Budget ya keemat na ho to null — andaza nahi lagta.
    within_budget: Optional[bool] = None
    over_budget_by_inr: Optional[float] = None


class Recommendation(BaseSchema):
    index: int
    name: str
    reason: str
    price_inr: Optional[float] = None
    duration_minutes: Optional[int] = None
    rating: Optional[float] = None


class TravelCompareRead(BaseSchema):
    plan_id: uuid.UUID
    budget_inr: Optional[float] = None
    options: List[CompareOption]
    within_budget_indexes: List[int]
    over_budget_indexes: List[int]
    cheapest: Optional[Recommendation] = None
    fastest: Optional[Recommendation] = None
    most_comfortable: Optional[Recommendation] = None
    notes: List[str]


class BookingIntentRead(BaseSchema):
    plan_id: uuid.UUID
    summary: str
    mode: TravelMode
    origin: Optional[str] = None
    destination: str
    travel_date: date
    return_date: Optional[date] = None
    travellers: int
    nights: Optional[int] = None
    budget_inr: Optional[float] = None
    selected_option: TravelOptionRead
    # Chune option ki asal capture keemat ya null; invent nahi.
    price_inr: Optional[float] = None
    confirm_token: str
    confirm_expires_at: datetime
    booking_execution: bool = False
    payment_execution: bool = False
    next_step: str


class BookingAttemptBody(BaseSchema):
    # Bina token bhi body chalegi taaki jawab 422 nahi, saaf 409
    # confirmation_required aaye; token ek-baar ka hai.
    confirm_token: Optional[str] = Field(default=None, max_length=200)


class BookingAttemptRead(BaseSchema):
    plan_id: uuid.UUID
    booked: bool = False
    status: Literal["not_configured"] = "not_configured"
    booking_execution: bool = False
    payment_execution: bool = False
    selected_option: TravelOptionRead
    price_inr: Optional[float] = None
    reason: str
    next_step: str


class ReminderLinkRead(BaseSchema):
    plan_id: uuid.UUID
    reminder_id: uuid.UUID
    created: bool
    title: str
    remind_at: datetime


class ExpenseNoteRead(BaseSchema):
    plan_id: uuid.UUID
    bill_id: uuid.UUID
    created: bool
    name: str
    # Sirf chune option ki asal keemat; na ho to null, invent nahi.
    amount_inr: Optional[float] = None
    due_date: date
    note: Optional[str] = None
