"""Consent event repository: sirf insert aur owner-scoped read.

Append-only ka matlab yahin pakka hota hai — is repository me update
ya delete ka koi raasta hi nahi hai. Account-delete / data-erasure
privacy service se hota hai, yahan se nahi.
"""

import uuid
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.privacy import ConsentEvent


class PrivacyRepository:
    def record_event(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        consent_type: str,
        previous_enabled: bool,
        new_enabled: bool,
        delete_existing: bool = False,
        deleted_count: Optional[int] = None,
        source: str = "api",
        policy_version: Optional[str] = None,
        created_at: Optional[datetime] = None,
    ) -> ConsentEvent:
        """Naya consent event jodo. Commit caller karta hai, taaki
        consent badlaav aur uska record ek hi transaction me rahein —
        aadha kaam kabhi save nahi hota."""
        event = ConsentEvent(
            user_id=user_id,
            consent_type=consent_type,
            action="granted" if new_enabled else "revoked",
            previous_enabled=previous_enabled,
            new_enabled=new_enabled,
            delete_existing=delete_existing,
            deleted_count=deleted_count,
            source=source,
            policy_version=policy_version,
        )
        if created_at is not None:
            event.created_at = created_at
        db.add(event)
        db.flush()
        return event

    def list_events(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        limit: int,
        offset: int,
        consent_type: Optional[str] = None,
    ) -> Tuple[List[ConsentEvent], int]:
        """Sirf apne events, naye pehle. (page, total) wapas."""
        stmt = select(ConsentEvent).where(ConsentEvent.user_id == user_id)
        if consent_type is not None:
            stmt = stmt.where(ConsentEvent.consent_type == consent_type)
        total = int(
            db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
            or 0
        )
        page = list(
            db.scalars(
                stmt.order_by(ConsentEvent.created_at.desc(), ConsentEvent.id.desc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return page, total
