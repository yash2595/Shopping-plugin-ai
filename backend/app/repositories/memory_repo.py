"""Memory repository: har query owner-scoped (user_id) hai, taaki dusre
user ki yaad kabhi leak na ho. Cross-user id par row milegi hi nahi.
Expired yaadein (expires_at beet chuka ho) read me nahi aati."""

import uuid
from datetime import datetime, timezone
from typing import List, Optional, Sequence

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.brain import MemoryConsent, UserMemory


def _not_expired(now: Optional[datetime] = None):
    moment = now or datetime.now(timezone.utc)
    return or_(UserMemory.expires_at.is_(None), UserMemory.expires_at > moment)


class MemoryRepository:
    def get_consent(self, db: Session, user_id: uuid.UUID) -> Optional[MemoryConsent]:
        return db.get(MemoryConsent, user_id)

    def list_memories(
        self,
        db: Session,
        user_id: uuid.UUID,
        kind: Optional[str] = None,
        limit: int = 200,
        include_expired: bool = False,
    ) -> List[UserMemory]:
        stmt = select(UserMemory).where(UserMemory.user_id == user_id)
        if not include_expired:
            stmt = stmt.where(_not_expired())
        if kind:
            stmt = stmt.where(UserMemory.kind == kind)
        stmt = stmt.order_by(UserMemory.updated_at.desc(), UserMemory.id.desc()).limit(max(1, min(limit, 500)))
        return list(db.scalars(stmt).all())

    def get_memory(
        self, db: Session, user_id: uuid.UUID, memory_id: uuid.UUID
    ) -> Optional[UserMemory]:
        stmt = select(UserMemory).where(
            UserMemory.id == memory_id,
            UserMemory.user_id == user_id,
            _not_expired(),
        )
        return db.scalars(stmt).first()

    def get_by_key(
        self, db: Session, user_id: uuid.UUID, kind: str, key: str
    ) -> Optional[UserMemory]:
        # Expired row bhi milegi taaki upsert usi row ko taaza kar sake,
        # doosri row na bane.
        stmt = select(UserMemory).where(
            UserMemory.user_id == user_id,
            UserMemory.kind == kind,
            UserMemory.key == key,
        )
        return db.scalars(stmt).first()

    def count_memories(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(UserMemory)
            .where(UserMemory.user_id == user_id, _not_expired())
        )
        return int(db.scalar(stmt) or 0)

    def delete_memory(
        self, db: Session, user_id: uuid.UUID, memory_id: uuid.UUID
    ) -> bool:
        stmt = delete(UserMemory).where(
            UserMemory.id == memory_id,
            UserMemory.user_id == user_id,
        )
        return db.execute(stmt).rowcount > 0

    def delete_by_keys(
        self, db: Session, user_id: uuid.UUID, kind: str, keys: Sequence[str]
    ) -> List[str]:
        """Di gayi keys ki yaadein mitao; asal me miti keys wapas do."""
        if not keys:
            return []
        existing = list(
            db.scalars(
                select(UserMemory.key).where(
                    UserMemory.user_id == user_id,
                    UserMemory.kind == kind,
                    UserMemory.key.in_(list(keys)),
                )
            ).all()
        )
        if existing:
            db.execute(
                delete(UserMemory).where(
                    UserMemory.user_id == user_id,
                    UserMemory.kind == kind,
                    UserMemory.key.in_(existing),
                )
            )
        return existing

    def purge_expired(self, db: Session, user_id: uuid.UUID) -> int:
        """Expiry beet chuki yaadein hamesha ke liye mitao."""
        stmt = delete(UserMemory).where(
            UserMemory.user_id == user_id,
            UserMemory.expires_at.is_not(None),
            UserMemory.expires_at <= datetime.now(timezone.utc),
        )
        return db.execute(stmt).rowcount or 0

    def touch_last_used(
        self, db: Session, user_id: uuid.UUID, memory_ids: Sequence[uuid.UUID]
    ) -> None:
        if not memory_ids:
            return
        db.execute(
            update(UserMemory)
            .where(
                UserMemory.user_id == user_id,
                UserMemory.id.in_(list(memory_ids)),
            )
            .values(last_used_at=datetime.now(timezone.utc))
        )

    def delete_all_memories(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = delete(UserMemory).where(UserMemory.user_id == user_id)
        return db.execute(stmt).rowcount
