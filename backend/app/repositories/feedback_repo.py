"""Feedback repository: har query owner-scoped (user_id) hai."""

import uuid
from typing import List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.brain import Feedback


class FeedbackRepository:
    def list_feedback(
        self,
        db: Session,
        user_id: uuid.UUID,
        limit: int = 200,
        offset: int = 0,
        oldest_first: bool = False,
    ) -> List[Feedback]:
        order = (
            Feedback.created_at.asc()
            if oldest_first
            else Feedback.created_at.desc()
        )
        stmt = (
            select(Feedback)
            .where(Feedback.user_id == user_id)
            .order_by(order, Feedback.id)
            .limit(max(1, min(limit, 1000)))
            .offset(max(0, offset))
        )
        return list(db.scalars(stmt).all())

    def count_feedback(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Feedback)
            .where(Feedback.user_id == user_id)
        )
        return int(db.scalar(stmt) or 0)

    def get_feedback(
        self, db: Session, user_id: uuid.UUID, feedback_id: uuid.UUID
    ) -> Optional[Feedback]:
        stmt = select(Feedback).where(
            Feedback.id == feedback_id,
            Feedback.user_id == user_id,
        )
        return db.scalars(stmt).first()

    def delete_feedback(
        self, db: Session, user_id: uuid.UUID, feedback_id: uuid.UUID
    ) -> bool:
        stmt = delete(Feedback).where(
            Feedback.id == feedback_id,
            Feedback.user_id == user_id,
        )
        return db.execute(stmt).rowcount > 0
