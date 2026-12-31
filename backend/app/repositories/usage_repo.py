import datetime
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.usage import UsageCounter


class UsageRepository:
    def increment_and_get_count(
        self,
        db: Session,
        user_id: uuid.UUID,
        day: datetime.date,
        key: str,
    ) -> int:
        """
        Atomically increment counter for (user_id, day, key) and return the updated count.
        """
        if key in {"ai_daily", "speech_daily"}:
            # One database-wide admission lock spans the sum and increment.
            # Fresh anonymous identities and separate API workers share this cap.
            db.execute(text("SELECT pg_advisory_xact_lock(1935762481)"))
            config = get_settings()
            limit = (
                config.GLOBAL_AI_REQUESTS_PER_DAY
                if key == "ai_daily"
                else config.GLOBAL_SPEECH_REQUESTS_PER_DAY
            )
            total = db.scalar(
                select(func.coalesce(func.sum(UsageCounter.count), 0)).where(
                    UsageCounter.day == day, UsageCounter.key == key
                )
            )
            if total >= limit:
                raise HTTPException(
                    status_code=429,
                    detail={
                        "code": "GLOBAL_USAGE_LIMIT_REACHED",
                        "message": "Today's service capacity is exhausted. Please try after the UTC daily reset.",
                    },
                )
        stmt = (
            insert(UsageCounter)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                day=day,
                key=key,
                count=1,
            )
            .on_conflict_do_update(
                constraint="uq_usage_counters_user_day_key",
                set_={"count": UsageCounter.count + 1},
            )
            .returning(UsageCounter.count)
        )
        return db.scalar(stmt) or 1

    def refund(
        self,
        db: Session,
        user_id: uuid.UUID,
        day: datetime.date,
        key: str,
    ) -> None:
        """Nakam call ki ginati wapas karo (0 se neeche kabhi nahi).

        Voice me quota pehle gina jata hai taaki seema paar na ho,
        par provider fail/busy/rate-limit par user ki roz ki seema
        khana galat hai — khaaskar jab frontend server jagane ke
        liye wahi call dobara bhejta hai.
        """
        db.execute(
            text(
                "UPDATE usage_counters SET count = GREATEST(count - 1, 0) "
                "WHERE user_id = :user_id AND day = :day AND key = :key"
            ),
            {"user_id": user_id, "day": day, "key": key},
        )

    def get_count(
        self,
        db: Session,
        user_id: uuid.UUID,
        day: datetime.date,
        key: str,
    ) -> int:
        stmt = select(UsageCounter.count).where(
            UsageCounter.user_id == user_id,
            UsageCounter.day == day,
            UsageCounter.key == key,
        )
        val = db.scalar(stmt)
        return val if val is not None else 0
