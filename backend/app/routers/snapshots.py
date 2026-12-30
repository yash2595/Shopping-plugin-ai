import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user, get_snapshot_service, get_usage_repo
from app.repositories.usage_repo import UsageRepository
from app.models.user import User
from app.schemas.snapshot import SnapshotCreate, SnapshotResponse
from app.services.snapshot_service import SnapshotService

router = APIRouter(prefix="/v1/snapshots", tags=["snapshots"])


@router.post("", response_model=SnapshotResponse, status_code=status.HTTP_201_CREATED)
def create_snapshot(
    data: SnapshotCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    snapshot_service: SnapshotService = Depends(get_snapshot_service),
    usage_repo: UsageRepository = Depends(get_usage_repo),
):
    """
    Ingest a product snapshot captured by the Chrome extension.
    Upserts listing, records snapshot, and tracks price observation.
    """
    # Snapshot ingestion previously had no quota at all, unlike the
    # observation endpoint it feeds into.
    count = usage_repo.increment_and_get_count(
        db,
        user_id=current_user.id,
        day=datetime.datetime.now(datetime.timezone.utc).date(),
        key="snapshot_daily",
    )
    if count > get_settings().MAX_SNAPSHOTS_PER_USER_PER_DAY:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "RATE_LIMITED",
                "message": "Daily snapshot limit reached. Please retry tomorrow.",
            },
        )
    return snapshot_service.process_snapshot(
        db=db,
        user=current_user,
        data=data,
    )
