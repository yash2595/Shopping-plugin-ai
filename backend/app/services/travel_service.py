"""Travel (yatra) service: plan, options, compare, booking gate.

Design ke pakke niyam:
- Har raasta owner-scoped hai; dusre user ki id 404 hai.
- Create/select/reminder-link/expense-note/cancel bina
  ``confirmed=true`` ke kuch nahi badalta (409
  confirmation_required).
- Options frontend capture se aate hain; keemat/rating/samaya jo
  capture me nahi tha woh null rehta hai. Compare sirf asal
  capture mulyon par salah deta hai — jis mulya ka data hi nahi,
  uski salah null hai aur wajah notes me saaf likhi hai.
- Booking/payment asal me hota hi nahi. Booking-intent summary +
  ek-baar ka confirm token deta hai (sirf hash store hota hai);
  booking-attempt bina/galat/expired/dobara token par 409 hai, aur
  sahi token par bhi imaandaar ``booked=false,
  status=not_configured`` — provider juda hi nahi hai, payment ka
  raasta band hai.
- Reminder-link asal Reminder banata hai (yatra se pehle), ek plan
  ka ek hi; expense-note asal Bill record hai kharch note ke roop
  me, rakam sirf chune option ki asal keemat ya null.
- Samay Asia/Calcutta ki ghadi se samjha jata hai (aaj ki tareekh,
  reminder ka pal); store UTC-aware hota hai.
"""

import decimal
import hashlib
import hmac
import secrets
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.calendar import Bill, Reminder
from app.models.travel import MAX_TRAVEL_OPTIONS, TravelPlan
from app.models.user import User
from app.repositories.calendar_repo import CalendarRepository
from app.repositories.travel_repo import TravelRepository
from app.schemas.travel import (
    TravelOptionIn,
    TravelOptionsCreate,
    TravelPlanCreate,
)
from app.services.calendar_service import IST


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _option_dict(option: TravelOptionIn) -> Dict[str, Any]:
    """Capture option ko JSON-safe roop me; jo nahi tha woh null."""
    return {
        "name": option.name,
        "mode": option.mode,
        "departure_text": option.departure_text,
        "arrival_text": option.arrival_text,
        "duration_minutes": option.duration_minutes,
        "price_inr": (
            float(option.price_inr)
            if option.price_inr is not None
            else None
        ),
        "rating": option.rating,
        "source_url": option.source_url,
        "source_text": option.source_text,
    }


def _dedupe_key(option: Dict[str, Any]) -> tuple:
    return (
        (option.get("name") or "").strip().lower(),
        option.get("mode"),
        option.get("departure_text"),
        option.get("arrival_text"),
        option.get("duration_minutes"),
        option.get("price_inr"),
        option.get("source_url"),
    )


def _fmt_inr(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


class TravelService:
    def __init__(
        self,
        repo: Optional[TravelRepository] = None,
        calendar_repo: Optional[CalendarRepository] = None,
    ):
        self.repo = repo or TravelRepository()
        self.calendar_repo = calendar_repo or CalendarRepository()

    # -- plan banana / padhna -------------------------------------------
    def create_plan(
        self,
        db: Session,
        user: User,
        data: TravelPlanCreate,
        *,
        now: Optional[datetime] = None,
    ) -> Tuple[Optional[TravelPlan], Optional[str]]:
        if not data.confirmed:
            return None, "confirmation_required"
        now = now or utc_now()
        today = now.astimezone(IST).date()
        if data.travel_date < today:
            return None, "travel_date_in_past"
        settings = get_settings()
        if (
            self.repo.count_active_plans(db, user.id)
            >= settings.MAX_TRAVEL_PLANS_PER_USER
        ):
            return None, "TRAVEL_PLAN_LIMIT_REACHED"
        plan = self.repo.create_plan(
            db,
            user_id=user.id,
            mode=data.mode,
            origin=data.origin,
            destination=data.destination,
            travel_date=data.travel_date,
            return_date=data.return_date,
            travellers=data.travellers,
            nights=data.nights,
            budget_inr=data.budget_inr,
            status="draft",
            options=[],
            selected_option=None,
        )
        db.commit()
        db.refresh(plan)
        return plan, None

    def list_plans(self, db: Session, user: User) -> List[TravelPlan]:
        return self.repo.list_plans(db, user.id)

    def get_plan(
        self, db: Session, user: User, plan_id: uuid.UUID
    ) -> Tuple[Optional[TravelPlan], Optional[str]]:
        plan = self.repo.get_plan(db, plan_id, user.id)
        if plan is None:
            return None, "not_found"
        return plan, None

    # -- options capture --------------------------------------------------
    def add_options(
        self,
        db: Session,
        user: User,
        plan_id: uuid.UUID,
        data: TravelOptionsCreate,
    ) -> Tuple[Optional[TravelPlan], Optional[str]]:
        """Capture options jodo (append). Exact duplicate hatt ta hai;
        kul 30 se zyada kabhi nahi — zyada ho to kuch nahi judta."""
        plan = self.repo.get_plan_for_update(db, plan_id, user.id)
        if plan is None:
            db.rollback()
            return None, "not_found"
        if plan.status == "cancelled":
            db.rollback()
            return None, "plan_cancelled"
        existing = list(plan.options or [])
        seen = {_dedupe_key(option) for option in existing}
        fresh: List[Dict[str, Any]] = []
        for option in data.options:
            as_dict = _option_dict(option)
            key = _dedupe_key(as_dict)
            if key in seen:
                continue
            seen.add(key)
            fresh.append(as_dict)
        if len(existing) + len(fresh) > MAX_TRAVEL_OPTIONS:
            db.rollback()
            return None, "options_limit_reached"
        plan.options = existing + fresh
        if plan.status == "draft" and plan.options:
            plan.status = "options_ready"
        plan.updated_at = utc_now()
        db.commit()
        db.refresh(plan)
        return plan, None

    # -- compare ------------------------------------------------------------
    def compare(
        self, db: Session, user: User, plan_id: uuid.UUID
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        plan = self.repo.get_plan(db, plan_id, user.id)
        if plan is None:
            return None, "not_found"
        options = list(plan.options or [])
        budget = (
            float(plan.budget_inr) if plan.budget_inr is not None else None
        )
        compared: List[Dict[str, Any]] = []
        within: List[int] = []
        over: List[int] = []
        for index, option in enumerate(options):
            price = option.get("price_inr")
            within_budget: Optional[bool] = None
            over_by: Optional[float] = None
            if budget is not None and price is not None:
                within_budget = price <= budget
                if within_budget:
                    within.append(index)
                else:
                    over.append(index)
                    over_by = round(price - budget, 2)
            compared.append(
                {
                    "index": index,
                    "option": option,
                    "within_budget": within_budget,
                    "over_budget_by_inr": over_by,
                }
            )

        notes: List[str] = []
        cheapest = self._recommend(
            options,
            key=lambda o: o.get("price_inr"),
            pick=min,
            reason=lambda o: (
                f"Sabse sasta option hai: {_fmt_inr(o['price_inr'])} INR"
                + (
                    f", budget ke andar hai ({_fmt_inr(budget)} INR)."
                    if budget is not None and o["price_inr"] <= budget
                    else (
                        f", lekin budget ({_fmt_inr(budget)} INR) se "
                        f"{_fmt_inr(o['price_inr'] - budget)} INR zyada hai."
                        if budget is not None
                        else "."
                    )
                )
            ),
        )
        if cheapest is None and options:
            notes.append(
                "Kisi option ki keemat capture me nahi hai, isliye "
                "sabse sasta wala nahi chuna ja sakta; keemat invent "
                "nahi ki gayi."
            )
        fastest = self._recommend(
            options,
            key=lambda o: o.get("duration_minutes"),
            pick=min,
            reason=lambda o: (
                f"Sabse tez hai: {o['duration_minutes']} minute ka "
                "samaya capture me dikha tha."
            ),
        )
        if fastest is None and options:
            notes.append(
                "Kisi option ka samaya (duration) capture me nahi "
                "hai, isliye sabse tez wala nahi chuna ja sakta."
            )
        most_comfortable = self._recommend(
            options,
            key=lambda o: o.get("rating"),
            pick=max,
            reason=lambda o: (
                f"Sabse zyada rating hai: {o['rating']}/5 capture me "
                "dikhi thi, isliye aaramdayak salah yahi hai."
            ),
        )
        if most_comfortable is None and options:
            notes.append(
                "Kisi option ki rating capture me nahi hai, isliye "
                "aaramdayak salah nahi di ja sakti; rating invent "
                "nahi ki gayi."
            )
        if not options:
            notes.append(
                "Abhi koi option capture nahi hua hai; pehle options "
                "jodo, phir tulna hogi."
            )
        if budget is None and options:
            notes.append(
                "Plan me budget nahi diya gaya, isliye budget ke "
                "andar/bahar ki jaanch nahi hui."
            )
        elif budget is not None and options and not within and not over:
            notes.append(
                "Kisi option ki keemat nahi hai, isliye budget se "
                "tulna nahi ho sakti."
            )
        return {
            "plan_id": plan.id,
            "budget_inr": budget,
            "options": compared,
            "within_budget_indexes": within,
            "over_budget_indexes": over,
            "cheapest": cheapest,
            "fastest": fastest,
            "most_comfortable": most_comfortable,
            "notes": notes,
        }, None

    @staticmethod
    def _recommend(options, *, key, pick, reason):
        """Sirf un options me se chuno jinka woh mulya asal me hai."""
        candidates = [
            (index, option)
            for index, option in enumerate(options)
            if key(option) is not None
        ]
        if not candidates:
            return None
        best_value = pick(key(option) for _, option in candidates)
        tied = [
            (index, option)
            for index, option in candidates
            if key(option) == best_value
        ]
        # Barabari par pehla capture kram hi rehta hai (index chhota).
        index, option = tied[0]
        return {
            "index": index,
            "name": option.get("name"),
            "reason": reason(option),
            "price_inr": option.get("price_inr"),
            "duration_minutes": option.get("duration_minutes"),
            "rating": option.get("rating"),
        }

    # -- select -------------------------------------------------------------
    def select_option(
        self,
        db: Session,
        user: User,
        plan_id: uuid.UUID,
        *,
        option_index: int,
        confirmed: bool,
    ) -> Tuple[Optional[TravelPlan], Optional[str]]:
        plan = self.repo.get_plan_for_update(db, plan_id, user.id)
        if plan is None:
            db.rollback()
            return None, "not_found"
        if plan.status == "cancelled":
            db.rollback()
            return None, "plan_cancelled"
        if not confirmed:
            db.rollback()
            return None, "confirmation_required"
        options = list(plan.options or [])
        if option_index >= len(options):
            db.rollback()
            return None, "invalid_option_index"
        plan.selected_option = dict(options[option_index])
        plan.status = "selected"
        # Chunav badla to purana booking token bekaar: summary ab
        # purani nahi rahi, naya intent lena hoga.
        plan.confirm_token_hash = None
        plan.confirm_expires_at = None
        plan.updated_at = utc_now()
        db.commit()
        db.refresh(plan)
        return plan, None

    # -- booking gate ---------------------------------------------------------
    def _summary(self, plan: TravelPlan) -> str:
        selected = plan.selected_option or {}
        route = (
            f"{plan.origin} se {plan.destination}"
            if plan.origin
            else plan.destination
        )
        price = selected.get("price_inr")
        price_text = (
            f"Keemat capture me {_fmt_inr(price)} INR dikhi thi."
            if price is not None
            else "Keemat capture me nahi dikhi thi, isliye rakam "
            "khaali hai; invent nahi ki gayi."
        )
        return (
            f"{plan.mode} yatra: {route}, tareekh "
            f"{plan.travel_date.isoformat()}"
            + (
                f", wapsi {plan.return_date.isoformat()}"
                if plan.return_date
                else ""
            )
            + f", {plan.travellers} yatri"
            + (f", {plan.nights} raat" if plan.nights else "")
            + f". Chuna option: {selected.get('name')}. {price_text} "
            "Dhyaan do: asal booking/payment abhi juda hi nahi hai; "
            "confirm karne par bhi booking nahi hogi, sirf ye "
            "imaandaar seema milegi."
        )

    def booking_intent(
        self, db: Session, user: User, plan_id: uuid.UUID
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Summary + ek-baar ka token. Sirf hash store hota hai;
        naya intent purane token ko badal deta hai."""
        plan = self.repo.get_plan_for_update(db, plan_id, user.id)
        if plan is None:
            db.rollback()
            return None, "not_found"
        if plan.status == "cancelled":
            db.rollback()
            return None, "plan_cancelled"
        if not plan.selected_option:
            db.rollback()
            return None, "no_selected_option"
        token = secrets.token_urlsafe(32)
        expires = utc_now() + timedelta(
            minutes=get_settings().TRAVEL_CONFIRM_TOKEN_TTL_MINUTES
        )
        plan.confirm_token_hash = hashlib.sha256(
            token.encode("utf-8")
        ).hexdigest()
        plan.confirm_expires_at = expires
        plan.updated_at = utc_now()
        db.commit()
        db.refresh(plan)
        selected = plan.selected_option or {}
        return {
            "plan_id": plan.id,
            "summary": self._summary(plan),
            "mode": plan.mode,
            "origin": plan.origin,
            "destination": plan.destination,
            "travel_date": plan.travel_date,
            "return_date": plan.return_date,
            "travellers": plan.travellers,
            "nights": plan.nights,
            "budget_inr": (
                float(plan.budget_inr)
                if plan.budget_inr is not None
                else None
            ),
            "selected_option": selected,
            "price_inr": selected.get("price_inr"),
            "confirm_token": token,
            "confirm_expires_at": expires,
            "booking_execution": False,
            "payment_execution": False,
            "next_step": (
                "Summary padh kar sahi lage to confirm_token ke saath "
                "booking-attempt bhejo. Token ek-baar ka hai aur "
                "jaldi expire hota hai. Asal booking/payment abhi "
                "juda nahi hai."
            ),
        }, None

    def booking_attempt(
        self,
        db: Session,
        user: User,
        plan_id: uuid.UUID,
        *,
        confirm_token: Optional[str],
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Gate jaanch: bina/galat/expired/dobara token 409.

        Sahi token ek-baar me kharch ho jata hai, phir bhi jawab
        booked=false, status=not_configured hai — provider juda hi
        nahi, payment ka raasta band hai. Kuch book nahi hota.
        """
        plan = self.repo.get_plan_for_update(db, plan_id, user.id)
        if plan is None:
            db.rollback()
            return None, "not_found"
        if plan.status == "cancelled":
            db.rollback()
            return None, "plan_cancelled"
        provided = hashlib.sha256(
            (confirm_token or "").encode("utf-8")
        ).hexdigest()
        expires = plan.confirm_expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if (
            not confirm_token
            or not plan.confirm_token_hash
            or not hmac.compare_digest(provided, plan.confirm_token_hash)
            or expires is None
            or expires <= utc_now()
            or not plan.selected_option
        ):
            db.rollback()
            return None, "confirmation_required"
        # Ek-baar ka token kharch: dobara wahi token kabhi nahi chalega.
        plan.confirm_token_hash = None
        plan.confirm_expires_at = None
        plan.updated_at = utc_now()
        selected = dict(plan.selected_option or {})
        db.commit()
        return {
            "plan_id": plan.id,
            "booked": False,
            "status": "not_configured",
            "booking_execution": False,
            "payment_execution": False,
            "selected_option": selected,
            "price_inr": selected.get("price_inr"),
            "reason": (
                "Asal booking/payment provider abhi juda hi nahi "
                "hai, isliye kuch book nahi hua aur koi payment "
                "nahi kata. Ye seema imaandaari se batayi ja rahi "
                "hai; jhoothi booking nahi dikhayi jayegi."
            ),
            "next_step": (
                "Chune option ko asal site/app par khud book karo, "
                "ya provider judne ke baad dobara koshish karo. "
                "Plan aur chuna option yahan surakshit hai."
            ),
        }, None

    # -- reminder / expense note -------------------------------------------
    def reminder_link(
        self,
        db: Session,
        user: User,
        plan_id: uuid.UUID,
        *,
        confirmed: bool,
        now: Optional[datetime] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Yatra se pehle ka asal Reminder; ek plan ka ek hi.

        Pal: yatra se ek din pehle subah 9 baje IST; woh beet gaya
        ho to yatra wale din subah 8 baje IST; woh bhi beet gaya ho
        to saaf 409 — beete pal ka reminder invent nahi hota.
        """
        plan = self.repo.get_plan_for_update(db, plan_id, user.id)
        if plan is None:
            db.rollback()
            return None, "not_found"
        if plan.status == "cancelled":
            db.rollback()
            return None, "plan_cancelled"
        if not confirmed:
            db.rollback()
            return None, "confirmation_required"
        if plan.reminder_id is not None:
            existing = self.calendar_repo.get_reminder(
                db, plan.reminder_id, user.id
            )
            if existing is not None:
                db.rollback()
                return {
                    "plan_id": plan.id,
                    "reminder_id": existing.id,
                    "created": False,
                    "title": existing.title,
                    "remind_at": existing.remind_at,
                }, None
            plan.reminder_id = None  # purana mit chuka; naya banega
        now = now or utc_now()
        remind_at = self._reminder_moment(plan.travel_date, now)
        if remind_at is None:
            db.rollback()
            return None, "reminder_time_past"
        settings = get_settings()
        if (
            self.calendar_repo.count_active_reminders(db, user.id)
            >= settings.MAX_ACTIVE_REMINDERS_PER_USER
        ):
            db.rollback()
            return None, "REMINDER_LIMIT_REACHED"
        route = (
            f"{plan.origin} se {plan.destination}"
            if plan.origin
            else plan.destination
        )
        title = f"Yatra: {route} ({plan.mode})"[:200]
        selected = plan.selected_option or {}
        note = (
            f"Travel plan: {route}, tareekh "
            f"{plan.travel_date.isoformat()}, {plan.travellers} yatri."
            + (
                f" Chuna option: {selected.get('name')}."
                if selected.get("name")
                else ""
            )
            + " Asal booking yahan se nahi hoti."
        )[:1000]
        reminder: Reminder = self.calendar_repo.create_reminder(
            db,
            user_id=user.id,
            title=title,
            remind_at=remind_at,
            recurrence="none",
            note=note,
            status="active",
            next_remind_at=remind_at,
        )
        plan.reminder_id = reminder.id
        plan.updated_at = utc_now()
        db.commit()
        return {
            "plan_id": plan.id,
            "reminder_id": reminder.id,
            "created": True,
            "title": reminder.title,
            "remind_at": reminder.remind_at,
        }, None

    @staticmethod
    def _reminder_moment(
        travel_date: date, now: datetime
    ) -> Optional[datetime]:
        day_before = datetime.combine(
            travel_date - timedelta(days=1), time(9, 0), tzinfo=IST
        ).astimezone(timezone.utc)
        if day_before > now:
            return day_before
        same_day = datetime.combine(
            travel_date, time(8, 0), tzinfo=IST
        ).astimezone(timezone.utc)
        if same_day > now:
            return same_day
        return None

    def expense_note(
        self,
        db: Session,
        user: User,
        plan_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Kharch note ke roop me asal Bill record; ek plan ka ek hi.

        Rakam sirf chune option ki asal capture keemat hai. Keemat
        capture me na ho to amount null rehta hai aur note me saaf
        likha hai — rakam invent kabhi nahi hoti. Payment yahan
        hota hi nahi; ye sirf note hai.
        """
        plan = self.repo.get_plan_for_update(db, plan_id, user.id)
        if plan is None:
            db.rollback()
            return None, "not_found"
        if plan.status == "cancelled":
            db.rollback()
            return None, "plan_cancelled"
        if not confirmed:
            db.rollback()
            return None, "confirmation_required"
        if not plan.selected_option:
            db.rollback()
            return None, "no_selected_option"
        if plan.bill_id is not None:
            existing = self.calendar_repo.get_bill(
                db, plan.bill_id, user.id
            )
            if existing is not None:
                db.rollback()
                return {
                    "plan_id": plan.id,
                    "bill_id": existing.id,
                    "created": False,
                    "name": existing.name,
                    "amount_inr": (
                        float(existing.amount_inr)
                        if existing.amount_inr is not None
                        else None
                    ),
                    "due_date": existing.due_date,
                    "note": existing.note,
                }, None
            plan.bill_id = None  # purana mit chuka; naya banega
        settings = get_settings()
        if (
            self.calendar_repo.count_pending_bills(db, user.id)
            >= settings.MAX_PENDING_BILLS_PER_USER
        ):
            db.rollback()
            return None, "BILL_LIMIT_REACHED"
        selected = plan.selected_option or {}
        price = selected.get("price_inr")
        name = f"Yatra kharch: {plan.destination} ({plan.mode})"[:200]
        note = (
            f"Travel plan ka kharch note: {plan.destination}, tareekh "
            f"{plan.travel_date.isoformat()}. Chuna option: "
            f"{selected.get('name')}. "
            + (
                f"Rakam chune option ki asal capture keemat hai: "
                f"{_fmt_inr(price)} INR. "
                if price is not None
                else "Chune option ki keemat capture me nahi thi, "
                "isliye rakam khaali rakhi gayi; invent nahi ki gayi. "
            )
            + "Ye sirf kharch note hai; asal payment yahan se nahi "
            "hota."
        )[:1000]
        bill: Bill = self.calendar_repo.create_bill(
            db,
            user_id=user.id,
            name=name,
            kind="bill",
            amount_inr=(
                decimal.Decimal(str(price))
                if price is not None
                else None
            ),
            due_date=plan.travel_date,
            recurrence="none",
            note=note,
            status="pending",
            anchor_day=plan.travel_date.day,
        )
        plan.bill_id = bill.id
        plan.updated_at = utc_now()
        db.commit()
        return {
            "plan_id": plan.id,
            "bill_id": bill.id,
            "created": True,
            "name": bill.name,
            "amount_inr": (
                float(bill.amount_inr)
                if bill.amount_inr is not None
                else None
            ),
            "due_date": bill.due_date,
            "note": bill.note,
        }, None

    # -- cancel ---------------------------------------------------------------
    def cancel_plan(
        self,
        db: Session,
        user: User,
        plan_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> Tuple[Optional[TravelPlan], Optional[str]]:
        plan = self.repo.get_plan_for_update(db, plan_id, user.id)
        if plan is None:
            db.rollback()
            return None, "not_found"
        if not confirmed:
            db.rollback()
            return None, "confirmation_required"
        if plan.status != "cancelled":
            plan.status = "cancelled"
            plan.confirm_token_hash = None
            plan.confirm_expires_at = None
            plan.updated_at = utc_now()
            db.commit()
            db.refresh(plan)
        else:
            db.rollback()
        return plan, None
