"""Parity queries — har query owner-scoped hai.

Dusre user ki row yahan kabhi milti hi nahi, isliye upar ki parat
imaandaari se 404 deti hai. Scheduled due claim atomic UPDATE hai:
do worker ek saath dauden to sirf ek jeetega — dohra run banna hi
nahi chahiye, aur notification dedupe_key dusri deewar hai.
"""

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.models.parity import (
    SavedShortcut,
    ScheduledBrowserTask,
    SitePermissionRule,
)


class ParityRepository:
    # -- saved shortcuts --------------------------------------------------
    def create_shortcut(self, db: Session, **values) -> SavedShortcut:
        row = SavedShortcut(**values)
        db.add(row)
        db.flush()
        return row

    def list_shortcuts(
        self, db: Session, user_id: uuid.UUID, limit: int = 200
    ) -> List[SavedShortcut]:
        stmt = (
            select(SavedShortcut)
            .where(SavedShortcut.user_id == user_id)
            .order_by(SavedShortcut.created_at.asc(), SavedShortcut.id.asc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def get_shortcut(
        self, db: Session, shortcut_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[SavedShortcut]:
        stmt = select(SavedShortcut).where(
            SavedShortcut.id == shortcut_id,
            SavedShortcut.user_id == user_id,
        )
        return db.scalars(stmt).first()

    def get_shortcut_by_trigger(
        self, db: Session, user_id: uuid.UUID, normalized_trigger: str
    ) -> Optional[SavedShortcut]:
        stmt = select(SavedShortcut).where(
            SavedShortcut.user_id == user_id,
            SavedShortcut.normalized_trigger == normalized_trigger,
        )
        return db.scalars(stmt).first()

    def count_shortcuts(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(SavedShortcut)
            .where(SavedShortcut.user_id == user_id)
        )
        return int(db.scalar(stmt) or 0)

    # -- scheduled browser tasks ------------------------------------------
    def create_scheduled_task(
        self, db: Session, **values
    ) -> ScheduledBrowserTask:
        row = ScheduledBrowserTask(**values)
        db.add(row)
        db.flush()
        return row

    def list_scheduled_tasks(
        self, db: Session, user_id: uuid.UUID, limit: int = 200
    ) -> List[ScheduledBrowserTask]:
        stmt = (
            select(ScheduledBrowserTask)
            .where(ScheduledBrowserTask.user_id == user_id)
            .order_by(
                case(
                    (ScheduledBrowserTask.status == "active", 0),
                    (ScheduledBrowserTask.status == "paused", 1),
                    else_=2,
                ),
                ScheduledBrowserTask.next_run_at.asc().nulls_last(),
                ScheduledBrowserTask.created_at.asc(),
                ScheduledBrowserTask.id.asc(),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def get_scheduled_task(
        self, db: Session, task_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[ScheduledBrowserTask]:
        stmt = select(ScheduledBrowserTask).where(
            ScheduledBrowserTask.id == task_id,
            ScheduledBrowserTask.user_id == user_id,
        )
        return db.scalars(stmt).first()

    def count_live_scheduled_tasks(
        self, db: Session, user_id: uuid.UUID
    ) -> int:
        stmt = (
            select(func.count())
            .select_from(ScheduledBrowserTask)
            .where(
                ScheduledBrowserTask.user_id == user_id,
                ScheduledBrowserTask.status.in_(("active", "paused")),
            )
        )
        return int(db.scalar(stmt) or 0)

    def due_scheduled_tasks(
        self, db: Session, now: datetime, limit: int
    ) -> List[ScheduledBrowserTask]:
        stmt = (
            select(ScheduledBrowserTask)
            .where(
                ScheduledBrowserTask.status == "active",
                ScheduledBrowserTask.next_run_at.is_not(None),
                ScheduledBrowserTask.next_run_at <= now,
            )
            .order_by(
                ScheduledBrowserTask.next_run_at.asc(),
                ScheduledBrowserTask.id.asc(),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def claim_scheduled_due(
        self,
        db: Session,
        task_id: uuid.UUID,
        due_at: datetime,
        *,
        next_run_at: Optional[datetime],
        status: str,
        now: datetime,
    ) -> Optional[ScheduledBrowserTask]:
        """Due pal atomic claim karo.

        Shart me wahi due pal hai jo padha tha; koi aur worker
        pehle claim kar chuka ho (ya user pause/cancel kar chuka
        ho) to ye UPDATE koi row nahi chhuegi — dohra run nahi.
        """
        stmt = (
            update(ScheduledBrowserTask)
            .where(
                ScheduledBrowserTask.id == task_id,
                ScheduledBrowserTask.status == "active",
                ScheduledBrowserTask.next_run_at == due_at,
            )
            .values(
                next_run_at=next_run_at,
                status=status,
                last_claimed_for=due_at,
                last_run_at=now,
                run_count=ScheduledBrowserTask.run_count + 1,
                updated_at=now,
            )
            .returning(ScheduledBrowserTask)
        )
        return db.scalars(stmt).first()

    # -- site permission rules ---------------------------------------------
    def list_site_rules(
        self, db: Session, user_id: uuid.UUID, limit: int = 500
    ) -> List[SitePermissionRule]:
        stmt = (
            select(SitePermissionRule)
            .where(SitePermissionRule.user_id == user_id)
            .order_by(
                SitePermissionRule.permission.asc(),
                SitePermissionRule.host.asc(),
                SitePermissionRule.id.asc(),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def get_site_rule(
        self, db: Session, rule_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[SitePermissionRule]:
        stmt = select(SitePermissionRule).where(
            SitePermissionRule.id == rule_id,
            SitePermissionRule.user_id == user_id,
        )
        return db.scalars(stmt).first()

    def get_site_rule_by_host(
        self, db: Session, user_id: uuid.UUID, host: str
    ) -> Optional[SitePermissionRule]:
        stmt = select(SitePermissionRule).where(
            SitePermissionRule.user_id == user_id,
            SitePermissionRule.host == host,
        )
        return db.scalars(stmt).first()

    def count_site_rules(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(SitePermissionRule)
            .where(SitePermissionRule.user_id == user_id)
        )
        return int(db.scalar(stmt) or 0)

    def create_site_rule(self, db: Session, **values) -> SitePermissionRule:
        row = SitePermissionRule(**values)
        db.add(row)
        db.flush()
        return row
