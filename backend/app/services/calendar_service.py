"""Reminder + bill service: CRUD, confirmation gate, due worker.

Design ke pakke niyam:
- Har raasta owner-scoped hai; dusre user ki id 404 hai.
- Delete / mark-paid bina ``confirmed=true`` ke kuch nahi badalta
  (409 confirmation_required). Asli payment yahan hai hi nahi —
  mark-paid sirf record hai ki user ne bahar bhar diya.
- Recurring bill paid ho to wahi row agle cycle par chali jati hai:
  due_date aage badhti hai (beete hue cycle chhodkar, aaj se aage
  ki pehli due date), status pending rehta hai, rakam/naam/note
  waisa hi. One-time bill status=paid ho jata hai. History ki
  alag row nahi banti; ``paid_at`` aakhri bhugtan ka samay hai.
- Due worker (``process_due``) maintenance job aur AI worker dono
  se chalta hai. Claim atomic hai aur notification dedupe_key par
  unique hai, isliye do worker / do run par bhi ek due pal ya ek
  bill cycle ki ek hi notification banti hai. Beete hue kai cycle
  ek notification me simat jate hain, next pal bhavishya me jata hai.
- Samay Asia/Calcutta ki ghadi se samjha jata hai (monthly din,
  bill ki "aaj" tareekh); store UTC-aware hota hai.
"""

import calendar as _calendar
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.calendar import Bill, Reminder
from app.models.user import User
from app.repositories.calendar_repo import CalendarRepository
from app.schemas.calendar import (
    BillCreate,
    BillUpdate,
    ReminderCreate,
    ReminderUpdate,
)


def _ist_zone():
    # Asia/Calcutta (IST, +05:30). Kuch machine par tzdata nahi hota;
    # IST me DST nahi hai, isliye fixed offset imaandaar fallback hai.
    for key in ("Asia/Kolkata", "Asia/Calcutta"):
        try:
            return ZoneInfo(key)
        except Exception:
            continue
    return timezone(timedelta(hours=5, minutes=30), "IST")


IST = _ist_zone()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _add_months_ist(moment: datetime, anchor_day: int) -> datetime:
    """IST ghadi par ek mahina aage, anchor din par wapas aakar."""
    local = moment.astimezone(IST)
    year = local.year + (1 if local.month == 12 else 0)
    month = 1 if local.month == 12 else local.month + 1
    day = min(anchor_day, _calendar.monthrange(year, month)[1])
    return local.replace(year=year, month=month, day=day).astimezone(
        timezone.utc
    )


def advance_reminder(
    due_at: datetime, recurrence: str, anchor_day: int, now: datetime
) -> Optional[datetime]:
    """Due pal ke baad ka agla pal jo ``now`` se aage ho (ya None)."""
    if recurrence == "none":
        return None
    nxt = due_at
    # Beete cycle simeto; seema rakho taaki purani row anant loop na kare.
    for _ in range(10000):
        if recurrence == "daily":
            nxt = nxt + timedelta(days=1)
        elif recurrence == "weekly":
            nxt = nxt + timedelta(days=7)
        elif recurrence == "monthly":
            nxt = _add_months_ist(nxt, anchor_day)
        else:  # pragma: no cover - schema/check constraint rokta hai
            return None
        if nxt > now:
            return nxt
    return nxt


def _add_months_date(day: date, anchor_day: int) -> date:
    year = day.year + (1 if day.month == 12 else 0)
    month = 1 if day.month == 12 else day.month + 1
    return date(
        year, month, min(anchor_day, _calendar.monthrange(year, month)[1])
    )


def advance_bill_due(
    due: date, recurrence: str, anchor_day: int, today: date
) -> date:
    """Paid ke baad ki due date: aaj se aage ki pehli cycle tareekh."""
    nxt = due
    for _ in range(10000):
        if recurrence == "weekly":
            nxt = nxt + timedelta(days=7)
        elif recurrence == "monthly":
            nxt = _add_months_date(nxt, anchor_day)
        else:  # pragma: no cover
            return nxt
        if nxt > today:
            return nxt
    return nxt


class CalendarService:
    def __init__(self, repo: Optional[CalendarRepository] = None):
        self.repo = repo or CalendarRepository()

    # -- reminders -------------------------------------------------------
    def create_reminder(
        self,
        db: Session,
        user: User,
        data: ReminderCreate,
        *,
        now: Optional[datetime] = None,
    ) -> Tuple[Optional[Reminder], Optional[str]]:
        if data.remind_at.tzinfo is None or data.remind_at.utcoffset() is None:
            return None, "REMINDER_TIMEZONE_REQUIRED"
        # Beeta samay wala reminder turant bajega — woh galti hai,
        # saaf rok, chupchaap store nahi.
        if data.remind_at.astimezone(timezone.utc) <= (now or utc_now()):
            return None, "REMINDER_IN_PAST"
        settings = get_settings()
        remind_at = data.remind_at.astimezone(timezone.utc)
        # Double-click / double-POST idempotency: thodi der ke andar
        # bilkul wahi reminder dobara aaye to wahi row wapas milegi,
        # dusri row nahi banegi. Advisory lock concurrent request
        # ko bhi kram me rakhta hai.
        window = settings.REMINDER_DUPLICATE_WINDOW_SECONDS
        if window > 0:
            fingerprint = "|".join(
                [
                    data.title,
                    remind_at.isoformat(),
                    data.recurrence,
                    data.note or "",
                ]
            )
            self.repo.lock_reminder_create(db, user.id, fingerprint)
            existing = self.repo.find_recent_duplicate_reminder(
                db,
                user_id=user.id,
                title=data.title,
                remind_at=remind_at,
                recurrence=data.recurrence,
                note=data.note,
                since=(now or utc_now()) - timedelta(seconds=window),
            )
            if existing is not None:
                db.commit()
                db.refresh(existing)
                return existing, None
        if (
            self.repo.count_active_reminders(db, user.id)
            >= settings.MAX_ACTIVE_REMINDERS_PER_USER
        ):
            return None, "REMINDER_LIMIT_REACHED"
        reminder = self.repo.create_reminder(
            db,
            user_id=user.id,
            title=data.title,
            remind_at=remind_at,
            recurrence=data.recurrence,
            note=data.note,
            status="active",
            next_remind_at=remind_at,
        )
        db.commit()
        db.refresh(reminder)
        return reminder, None

    def list_reminders(self, db: Session, user: User) -> List[Reminder]:
        return self.repo.list_reminders(db, user.id)

    def update_reminder(
        self,
        db: Session,
        user: User,
        reminder_id: uuid.UUID,
        data: ReminderUpdate,
    ) -> Tuple[Optional[Reminder], Optional[str]]:
        reminder = self.repo.get_reminder(db, reminder_id, user.id)
        if reminder is None:
            return None, "not_found"
        fields = data.model_fields_set
        now = utc_now()
        if "remind_at" in fields and data.remind_at is not None:
            if (
                data.remind_at.tzinfo is None
                or data.remind_at.utcoffset() is None
            ):
                return None, "REMINDER_TIMEZONE_REQUIRED"
            if data.remind_at.astimezone(timezone.utc) <= now:
                return None, "REMINDER_IN_PAST"
        if (
            "status" in fields
            and data.status == "active"
            and "remind_at" not in fields
            and reminder.remind_at is not None
            and reminder.remind_at.astimezone(timezone.utc) <= now
        ):
            return None, "REMINDER_IN_PAST"
        if "title" in fields and data.title is not None:
            reminder.title = data.title
        if "note" in fields:
            reminder.note = data.note
        if "recurrence" in fields and data.recurrence is not None:
            reminder.recurrence = data.recurrence
        if "remind_at" in fields and data.remind_at is not None:
            reminder.remind_at = data.remind_at.astimezone(timezone.utc)
        if "status" in fields and data.status is not None:
            reminder.status = data.status
        # next_remind_at hamesha status+remind_at se mel khaye:
        # active ho to agla pal remind_at (samay badla ho ya dobara
        # active hua ho); band ho to koi pal nahi. Sirf title/note/
        # recurrence badle to chalta hua next pal waisa hi rehta hai.
        if reminder.status != "active":
            reminder.next_remind_at = None
        elif "remind_at" in fields or "status" in fields:
            reminder.next_remind_at = reminder.remind_at
        elif reminder.next_remind_at is None:
            reminder.next_remind_at = reminder.remind_at
        reminder.updated_at = utc_now()
        db.commit()
        db.refresh(reminder)
        return reminder, None

    def delete_reminder(
        self,
        db: Session,
        user: User,
        reminder_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> Tuple[Optional[uuid.UUID], Optional[str]]:
        reminder = self.repo.get_reminder(db, reminder_id, user.id)
        if reminder is None:
            return None, "not_found"
        if not confirmed:
            return None, "confirmation_required"
        db.delete(reminder)
        db.commit()
        return reminder_id, None

    # -- bills -------------------------------------------------------------
    def create_bill(
        self,
        db: Session,
        user: User,
        data: BillCreate,
        *,
        now: Optional[datetime] = None,
    ) -> Tuple[Optional[Bill], Optional[str]]:
        # Beeti due tareekh wala bill saaf rok (aaj ki tareekh chalegi).
        today = (now or utc_now()).astimezone(IST).date()
        if data.due_date < today:
            return None, "BILL_DUE_IN_PAST"
        settings = get_settings()
        if (
            self.repo.count_pending_bills(db, user.id)
            >= settings.MAX_PENDING_BILLS_PER_USER
        ):
            return None, "BILL_LIMIT_REACHED"
        bill = self.repo.create_bill(
            db,
            user_id=user.id,
            name=data.name,
            kind=data.kind,
            amount_inr=data.amount_inr,
            due_date=data.due_date,
            recurrence=data.recurrence,
            note=data.note,
            status="pending",
            anchor_day=data.due_date.day,
        )
        db.commit()
        db.refresh(bill)
        return bill, None

    def list_bills(self, db: Session, user: User) -> List[Bill]:
        return self.repo.list_bills(db, user.id)

    def update_bill(
        self,
        db: Session,
        user: User,
        bill_id: uuid.UUID,
        data: BillUpdate,
    ) -> Tuple[Optional[Bill], Optional[str]]:
        bill = self.repo.get_bill(db, bill_id, user.id)
        if bill is None:
            return None, "not_found"
        fields = data.model_fields_set
        if (
            "due_date" in fields
            and data.due_date is not None
            and data.due_date < utc_now().astimezone(IST).date()
        ):
            return None, "BILL_DUE_IN_PAST"
        if "name" in fields and data.name is not None:
            bill.name = data.name
        if "amount_inr" in fields:
            bill.amount_inr = data.amount_inr
        if "note" in fields:
            bill.note = data.note
        if "recurrence" in fields and data.recurrence is not None:
            bill.recurrence = data.recurrence
        if "due_date" in fields and data.due_date is not None:
            if data.due_date != bill.due_date:
                # Nayi due tareekh = naya cycle; iski due-soon
                # notification phir se ban sakti hai.
                bill.last_notified_due_date = None
                bill.anchor_day = data.due_date.day
            bill.due_date = data.due_date
        bill.updated_at = utc_now()
        db.commit()
        db.refresh(bill)
        return bill, None

    def mark_paid(
        self,
        db: Session,
        user: User,
        bill_id: uuid.UUID,
        *,
        confirmed: bool,
        now: Optional[datetime] = None,
    ) -> Tuple[Optional[Bill], Optional[str]]:
        bill = self.repo.get_bill(db, bill_id, user.id)
        if bill is None:
            return None, "not_found"
        if not confirmed:
            return None, "confirmation_required"
        if bill.status == "paid":
            return None, "already_paid"
        now = now or utc_now()
        if (
            bill.recurrence in ("monthly", "weekly")
            and bill.paid_at is not None
            and bill.due_date > now.astimezone(IST).date()
            and (
                bill.paid_at
                if bill.paid_at.tzinfo is not None
                else bill.paid_at.replace(tzinfo=timezone.utc)
            )
            .astimezone(IST)
            .date()
            == now.astimezone(IST).date()
        ):
            # Recurring bill aaj hi paid mark hokar agle cycle par ja
            # chuka hai; dobara mark-paid ek cycle aur kha jayega —
            # dohra bhugtan record rok, chetaavni ke saath.
            return None, "already_paid"
        bill.paid_at = now
        if bill.recurrence in ("monthly", "weekly"):
            today = now.astimezone(IST).date()
            bill.due_date = advance_bill_due(
                bill.due_date,
                bill.recurrence,
                bill.anchor_day or bill.due_date.day,
                today,
            )
            bill.status = "pending"
            bill.last_notified_due_date = None
        else:
            bill.status = "paid"
        bill.updated_at = now
        db.commit()
        db.refresh(bill)
        return bill, None

    def delete_bill(
        self,
        db: Session,
        user: User,
        bill_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> Tuple[Optional[uuid.UUID], Optional[str]]:
        bill = self.repo.get_bill(db, bill_id, user.id)
        if bill is None:
            return None, "not_found"
        if not confirmed:
            return None, "confirmation_required"
        db.delete(bill)
        db.commit()
        return bill_id, None

    # -- due worker --------------------------------------------------------
    def process_due(
        self,
        db: Session,
        *,
        now: Optional[datetime] = None,
        commit: bool = True,
    ) -> dict:
        """Samay aa chuke reminders + kal tak due bills ki notification.

        Ek transaction me claim + notification: beech me fail ho to
        rollback, agla run wahi kaam imaandaari se dobara karega.
        Counts asal bane notification ke hain.
        """
        now = (now or utc_now()).astimezone(timezone.utc)
        limit = get_settings().DUE_NOTIFICATION_BATCH_SIZE
        reminder_created = 0
        bill_created = 0
        try:
            for reminder in self.repo.due_reminders(db, now, limit):
                due_at = reminder.next_remind_at
                if due_at is None:  # pragma: no cover - query rokta hai
                    continue
                anchor_day = reminder.remind_at.astimezone(IST).day
                nxt = advance_reminder(
                    due_at, reminder.recurrence, anchor_day, now
                )
                claimed = self.repo.claim_reminder_due(
                    db,
                    reminder.id,
                    due_at,
                    next_remind_at=nxt,
                    status="active" if nxt is not None else "done",
                    now=now,
                )
                if claimed is None:
                    continue  # dusra worker jeet gaya; duplicate nahi
                local = due_at.astimezone(IST)
                created = self.repo.create_notification(
                    db,
                    user_id=claimed.user_id,
                    kind="reminder",
                    title=claimed.title,
                    body=(
                        f"Yaad dilaya: {claimed.title} "
                        f"({local:%d %b %Y, %I:%M %p} IST)"
                    ),
                    source_id=claimed.id,
                    dedupe_key=(
                        f"reminder:{claimed.id}:{due_at.isoformat()}"
                    ),
                    payload={
                        "kind": "reminder",
                        "reminder_id": str(claimed.id),
                        "title": claimed.title,
                        "remind_at": due_at.isoformat(),
                        "recurrence": claimed.recurrence,
                        "note": claimed.note,
                    },
                    now=now,
                )
                if created is not None:
                    reminder_created += 1
            today = now.astimezone(IST).date()
            through = today + timedelta(days=1)
            for bill in self.repo.bills_due_soon(db, through, limit):
                due_date = bill.due_date
                claimed = self.repo.claim_bill_notification(
                    db, bill.id, due_date, now=now
                )
                if claimed is None:
                    continue
                when = (
                    "aaj"
                    if due_date == today
                    else "kal"
                    if due_date == through
                    else f"{due_date:%d %b %Y} ko (beet chuki hai)"
                )
                label = (
                    "Recharge" if claimed.kind == "recharge" else "Bill"
                )
                amount = (
                    f" Rakam: {claimed.amount_inr} INR."
                    if claimed.amount_inr is not None
                    else ""
                )
                created = self.repo.create_notification(
                    db,
                    user_id=claimed.user_id,
                    kind="bill_due",
                    title=f"{claimed.name} — {label.lower()} due hai",
                    body=(
                        f"{label} '{claimed.name}' {when} due hai "
                        f"({due_date.isoformat()}).{amount} "
                        "Payment yahan se nahi hota; bharne ke baad "
                        "mark-paid kar dena."
                    ),
                    source_id=claimed.id,
                    dedupe_key=(
                        f"bill:{claimed.id}:{due_date.isoformat()}:due_soon"
                    ),
                    payload={
                        "kind": "bill_due",
                        "bill_id": str(claimed.id),
                        "name": claimed.name,
                        "bill_kind": claimed.kind,
                        "amount_inr": (
                            float(claimed.amount_inr)
                            if claimed.amount_inr is not None
                            else None
                        ),
                        "due_date": due_date.isoformat(),
                        "recurrence": claimed.recurrence,
                    },
                    now=now,
                )
                if created is not None:
                    bill_created += 1
            if commit:
                db.commit()
        except Exception:
            if commit:
                db.rollback()
            raise
        return {
            "reminder_notifications_created": reminder_created,
            "bill_notifications_created": bill_created,
        }
