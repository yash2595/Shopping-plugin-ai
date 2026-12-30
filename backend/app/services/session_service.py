import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.session import Session as ChatSession
from app.models.user import User
from app.repositories.context_repo import ContextRepository
from app.repositories.session_repo import SessionRepository
from app.repositories.usage_repo import UsageRepository
from app.services.context_service import ContextService


class SessionService:
    def __init__(
        self,
        session_repo: Optional[SessionRepository] = None,
        context_repo: Optional[ContextRepository] = None,
        context_service: Optional[ContextService] = None,
    ):
        self.session_repo = session_repo or SessionRepository()
        self.context_repo = context_repo or ContextRepository()
        self.context_service = context_service or ContextService(
            context_repo=self.context_repo,
            session_repo=self.session_repo,
        )

    def create_session(
        self,
        db: Session,
        user: User,
        title: Optional[str] = None,
        carry_context_from: Optional[uuid.UUID] = None,
    ) -> ChatSession:
        # Roz ka cap: bina seema session banakar table bharna band.
        count = UsageRepository().increment_and_get_count(
            db,
            user_id=user.id,
            day=datetime.now(timezone.utc).date(),
            key="session_daily",
        )
        if count > get_settings().MAX_SESSIONS_PER_USER_PER_DAY:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "RATE_LIMITED",
                    "message": "Aaj ke naye session ki seema poori ho gayi.",
                },
            )
        session = self.session_repo.create_session(db, user_id=user.id, title=title)
        # B1: One context row is created together with every session.
        ctx = self.context_repo.create_context(db, user_id=user.id, session_id=session.id)
        if carry_context_from:
            self.context_service.carry_context_from_session(
                db,
                source_session_id=carry_context_from,
                target_context=ctx,
                user_id=user.id,
            )
        db.commit()
        db.refresh(session)
        return session

    def get_session(
        self,
        db: Session,
        user: User,
        session_id: uuid.UUID,
        *,
        message_limit: int = 200,
    ) -> Optional[ChatSession]:
        # Strictly filters by user_id. If belonging to another user, returns None (caller raises 404).
        # Messages bounded (sabse naye), poori history ek jawab me nahi.
        return self.session_repo.get_session_by_id(
            db, session_id=session_id, user_id=user.id, message_limit=message_limit
        )
