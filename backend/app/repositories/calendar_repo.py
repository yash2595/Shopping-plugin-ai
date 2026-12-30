"""Reminder/bill queries — har query owner-scoped hai.

Dusre user ki row yahan kabhi milti hi nahi, isliye upar ki parat
imaandaari se 404 deti hai (403 se existence leak nahi hota).
Due claim atomic UPDATE hai: do worker ek saath dauden to sirf ek
jeetega, dusre ko row milegi hi nahi — duplicate notification
banna hi nahi chahiye, aur dedupe_key unique index dusri deewar hai.
"""

import uuid
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import case, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.alert import AlertNotification
from app.models.calendar import Bill, Reminder


class CalendarRepository:
    # -- reminders -----------------------------------------------------
    def create_reminder(self, db: Session, **values) -> Reminder:
        reminder = Reminder(**values)
        db.add(reminder)
        db.flush()
        return reminder

    def lock_reminder_create(
        self, db: Session, user_id: uuid.UUID, fingerprint: str
    ) -> None:
        """Ek hi reminder ke do concurrent create ko kram me rakho.

        Transaction-scoped advisory lock hai: commit/rollback par
        khud chhoot jata hai. Iske bina dono request duplicate
        jaanch me khaali dekhkar do row bana deti thi.
        """
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(
                text(
                    "SELECT pg_advisory_xact_lock("
                    "hashtextextended(:key, 0))"
                ),
                {"key": f"reminder:{user_id}:{fingerprint}"},
            )

    def find_recent_duplicate_reminder(
        self,
        db: Session,
        *,
        user_id: uuid.UUID,
        title: str,
        remind_at: datetime,
        recurrence: str,
        note: Optional[str],
        since: datetime,
    ) -> Optional[Reminder]:
        stmt = (
            select(Reminder)
            .where(
                Reminder.user_id == user_id,
                Reminder.title == title,
                Reminder.remind_at == remind_at,
                Reminder.recurrence == recurrence,
                Reminder.status == "active",
                Reminder.created_at >= since,
                Reminder.note.is_(None)
                if note is None
                else Reminder.note == note,
            )
            .order_by(Reminder.created_at.asc(), Reminder.id.asc())
        )
        return db.scalars(stmt).first()

    def list_reminders(
        self, db: Session, user_id: uuid.UUID, limit: int = 200
    ) -> List[Reminder]:
        stmt = (
            select(Reminder)
            .where(Reminder.user_id == user_id)
            .order_by(
                case((Reminder.status == "active", 0), else_=1),
                Reminder.next_remind_at.asc().nulls_last(),
                Reminder.remind_at.asc(),
                Reminder.created_at.asc(),
                Reminder.id.asc(),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def get_reminder(
        self, db: Session, reminder_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[Reminder]:
        stmt = select(Reminder).where(
            Reminder.id == reminder_id, Reminder.user_id == user_id
        )
        return db.scalars(stmt).first()

    def count_active_reminders(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Reminder)
            .where(
                Reminder.user_id == user_id, Reminder.status == "active"
            )
        )
        return int(db.scalar(stmt) or 0)

    def due_reminders(
        self, db: Session, now: datetime, limit: int
    ) -> List[Reminder]:
        stmt = (
            select(Reminder)
            .where(
                Reminder.status == "active",
                Reminder.next_remind_at.is_not(None),
                Reminder.next_remind_at <= now,
            )
            .order_by(Reminder.next_remind_at.asc(), Reminder.id.asc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def claim_reminder_due(
        self,
        db: Session,
        reminder_id: uuid.UUID,
        due_at: datetime,
        *,
        next_remind_at: Optional[datetime],
        status: str,
        now: datetime,
    ) -> Optional[Reminder]:
        """Due pal ko atomic roop se claim karo.

        Shart me wahi due pal hai jo padha tha; koi aur worker pehle
        claim kar chuka ho to next/status badal chuka hoga aur ye
        UPDATE koi row nahi chhuegi.
        """
        stmt = (
            update(Reminder)
            .where(
                Reminder.id == reminder_id,
                Reminder.status == "active",
                Reminder.next_remind_at == due_at,
            )
            .values(
                next_remind_at=next_remind_at,
                status=status,
                last_notified_for=due_at,
                updated_at=now,
            )
            .returning(Reminder)
        )
        return db.scalars(stmt).first()

    # -- bills -----------------------------------------------------------
    def create_bill(self, db: Session, **values) -> Bill:
        bill = Bill(**values)
        db.add(bill)
        db.flush()
        return bill

    def list_bills(
        self, db: Session, user_id: uuid.UUID, limit: int = 200
    ) -> List[Bill]:
        stmt = (
            select(Bill)
            .where(Bill.user_id == user_id)
            .order_by(
                case((Bill.status == "pending", 0), else_=1),
                Bill.due_date.asc(),
                Bill.created_at.asc(),
                Bill.id.asc(),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def get_bill(
        self, db: Session, bill_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[Bill]:
        stmt = select(Bill).where(
            Bill.id == bill_id, Bill.user_id == user_id
        )
        return db.scalars(stmt).first()

    def count_pending_bills(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Bill)
            .where(Bill.user_id == user_id, Bill.status == "pending")
        )
        return int(db.scalar(stmt) or 0)

    def bills_due_soon(
        self, db: Session, through: date, limit: int
    ) -> List[Bill]:
        stmt = (
            select(Bill)
            .where(
                Bill.status == "pending",
                Bill.due_date <= through,
                (
                    Bill.last_notified_due_date.is_(None)
                    | (Bill.last_notified_due_date != Bill.due_date)
                ),
            )
            .order_by(Bill.due_date.asc(), Bill.id.asc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def claim_bill_notification(
        self,
        db: Session,
        bill_id: uuid.UUID,
        due_date: date,
        *,
        now: datetime,
    ) -> Optional[Bill]:
        """Ek cycle ki due-soon notification atomic claim karo."""
        stmt = (
            update(Bill)
            .where(
                Bill.id == bill_id,
                Bill.status == "pending",
                Bill.due_date == due_date,
                (
                    Bill.last_notified_due_date.is_(None)
                    | (Bill.last_notified_due_date != due_date)
                ),
            )
            .values(last_notified_due_date=due_date, updated_at=now)
            .returning(Bill)
        )
        return db.scalars(stmt).first()

    # -- notifications ---------------------------------------------------
    def create_notification(
        self,
        db: Session,
        *,
        user_id: uuid.UUID,
        kind: str,
        title: str,
        body: str,
        source_id: uuid.UUID,
        dedupe_key: str,
        payload: dict,
        now: datetime,
    ) -> Optional[AlertNotification]:
        """Dedupe key par ON CONFLICT DO NOTHING: dohra kabhi nahi."""
        stmt = (
            insert(AlertNotification)
            .values(
                id=uuid.uuid4(),
                alert_id=None,
                arm_count=None,
                user_id=user_id,
                kind=kind,
                title=title[:200],
                body=body[:1000],
                source_id=source_id,
                dedupe_key=dedupe_key,
                channel="extension",
                status="pending",
                payload=payload,
                created_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=[AlertNotification.dedupe_key],
                index_where=AlertNotification.dedupe_key.is_not(None),
            )
            .returning(AlertNotification)
        )
        return db.scalars(stmt).first()
