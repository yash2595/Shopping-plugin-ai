"""Privacy API: apna data export, consent record, account delete.

Teeno authenticated hain aur sirf apne account par chalte hain —
kisi aur ka user_id dene ka raasta hi nahi hai (extra field 422).
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models.user import User
from app.schemas.privacy import (
    AccountDeletionRead,
    ConsentEventPage,
    ConsentType,
    DeleteAccountRequest,
)
from app.services.privacy_service import (
    ACCOUNT_DELETE_NOTICE,
    EXPORT_DEFAULT_LIMIT,
    EXPORT_MAX_LIMIT,
    PrivacyService,
)

router = APIRouter(prefix="/v1/privacy", tags=["privacy"])


def get_privacy_service() -> PrivacyService:
    return PrivacyService()


@router.get("/export")
def export_own_data(
    limit: int = Query(default=EXPORT_DEFAULT_LIMIT, ge=1, le=EXPORT_MAX_LIMIT),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: PrivacyService = Depends(get_privacy_service),
):
    """Apna data ek JSON file me download karo. Har section par cap
    hai; cap se zyada ho to truncated flag saaf dikhega."""
    data = service.export_user_data(db, current_user, limit=limit)
    filename = (
        f"vaani-data-export-{datetime.now(timezone.utc).strftime('%Y%m%d')}.json"
    )
    return JSONResponse(
        content=data,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/consent-events", response_model=ConsentEventPage)
def own_consent_events(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    consent_type: Optional[ConsentType] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: PrivacyService = Depends(get_privacy_service),
):
    """Kab kis cheez ki izaazat di/hatayi — sirf apna record, naye
    pehle, pagination ke saath."""
    return service.list_consent_events(
        db,
        current_user,
        limit=limit,
        offset=offset,
        consent_type=consent_type,
    )


@router.delete("/account", response_model=AccountDeletionRead)
def delete_own_account(
    payload: DeleteAccountRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: PrivacyService = Depends(get_privacy_service),
):
    """Poora Vaani account identity samet mitao. Explicit
    confirmation zaroori hai: {"confirmation": "DELETE_MY_ACCOUNT"}.
    Bahari identity provider ka account isse nahi mit ta."""
    counts = service.delete_account(db, current_user.id)
    return AccountDeletionRead(
        deleted_counts=counts,
        notice=ACCOUNT_DELETE_NOTICE,
    )
