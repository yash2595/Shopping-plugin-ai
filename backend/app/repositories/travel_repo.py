"""Travel plan queries — har query owner-scoped hai.

Dusre user ki row yahan kabhi milti hi nahi, isliye upar ki parat
imaandaari se 404 deti hai (403 se existence leak nahi hota).
Badlaav wale raaste row ko FOR UPDATE lock karte hain taaki do
parallel request ek hi plan par duplicate reminder/bill ya dohra
token istemal na kar saken.
"""

import uuid
from typing import List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models.travel import TravelPlan


class TravelRepository:
    def create_plan(self, db: Session, **values) -> TravelPlan:
        plan = TravelPlan(**values)
        db.add(plan)
        db.flush()
        return plan

    def list_plans(
        self, db: Session, user_id: uuid.UUID, limit: int = 200
    ) -> List[TravelPlan]:
        stmt = (
            select(TravelPlan)
            .where(TravelPlan.user_id == user_id)
            .order_by(
                case((TravelPlan.status == "cancelled", 1), else_=0),
                TravelPlan.travel_date.asc(),
                TravelPlan.created_at.asc(),
                TravelPlan.id.asc(),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def get_plan(
        self, db: Session, plan_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[TravelPlan]:
        stmt = select(TravelPlan).where(
            TravelPlan.id == plan_id, TravelPlan.user_id == user_id
        )
        return db.scalars(stmt).first()

    def get_plan_for_update(
        self, db: Session, plan_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[TravelPlan]:
        stmt = (
            select(TravelPlan)
            .where(
                TravelPlan.id == plan_id,
                TravelPlan.user_id == user_id,
            )
            .with_for_update()
        )
        return db.scalars(stmt).first()

    def count_active_plans(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(TravelPlan)
            .where(
                TravelPlan.user_id == user_id,
                TravelPlan.status != "cancelled",
            )
        )
        return int(db.scalar(stmt) or 0)
