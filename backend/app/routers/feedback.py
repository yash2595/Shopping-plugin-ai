"""Feedback API: sahi/galat label, owner-scoped, eval export ke saath.
Isse koi model train nahi hota."""

import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, get_feedback_service
from app.models.user import User
from app.schemas.feedback import (
    FeedbackCreate,
    FeedbackEvalExport,
    FeedbackRead,
)
from app.services.feedback_service import FeedbackService

router = APIRouter(prefix="/v1/feedback", tags=["feedback"])


def _read(
    feedback, pii_masked=None, learning_applied=False, learning_note=None
) -> FeedbackRead:
    return FeedbackRead(
        id=feedback.id,
        verdict=feedback.verdict,
        route=feedback.route,
        user_message=feedback.user_message,
        assistant_response=feedback.assistant_response,
        correction=feedback.correction,
        reason=feedback.reason,
        created_at=feedback.created_at,
        pii_masked=pii_masked or [],
        learning_applied=learning_applied,
        learning_note=learning_note,
    )


@router.post("", response_model=FeedbackRead, status_code=status.HTTP_201_CREATED)
def create_feedback(
    payload: FeedbackCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: FeedbackService = Depends(get_feedback_service),
):
    """Kisi jawab par sahi/galat feedback do. Galat ho to correction ya
    reason zaroor do. Correction memory consent ON ho to preference
    memory me jata hai aur agli baar context bankar istemal hota hai
    (learning_applied/note me saaf dikhta hai); ye model training
    nahi hai."""
    feedback, masked, applied, note = service.create_feedback(
        db, current_user, payload
    )
    return _read(feedback, masked, applied, note)


@router.get("", response_model=List[FeedbackRead])
def list_feedback(
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: FeedbackService = Depends(get_feedback_service),
):
    """Apna diya hua feedback dekho (sirf apna, naya pehle)."""
    return [
        _read(f)
        for f in service.list_feedback(db, current_user, limit=limit, offset=offset)
    ]


@router.get("/export", response_model=FeedbackEvalExport)
def export_feedback(
    limit: int = Query(default=1000, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: FeedbackService = Depends(get_feedback_service),
):
    """Apna feedback eval-set format me export karo (purana pehle).
    Page kata ho to truncated=true aur total dikhega. Ye training nahi hai."""
    return service.export_eval(db, current_user, limit=limit, offset=offset)


@router.get("/{feedback_id}", response_model=FeedbackRead)
def get_feedback(
    feedback_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: FeedbackService = Depends(get_feedback_service),
):
    feedback = service.get_feedback(db, current_user, feedback_id)
    if feedback is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found"
        )
    return _read(feedback)


@router.delete("/{feedback_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_feedback(
    feedback_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: FeedbackService = Depends(get_feedback_service),
):
    if not service.delete_feedback(db, current_user, feedback_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
