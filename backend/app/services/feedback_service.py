"""Feedback ki neev: sahi/galat label store hota hai, eval export milta hai.

Learning loop (backend side, model training NAHI):
- Galat (incorrect) feedback ka correction/reason, agar user ki memory
  consent ON hai, to preference memory ``feedback_correction_<route>``
  me jata hai. Agli baar MemoryService.build_context() wahi correction
  preference/context bankar brain routing/jawab ko deta hai — behavior
  wahi se sudharta hai, koi model train nahi hota.
- Consent band ho to kuch memory me nahi jata (fail-closed); feedback
  sirf eval record rehta hai aur jawab me learning_applied=False ke
  saath wajah saaf dikhti hai.
- Sahi (correct) feedback eval ke liye record hota hai; usse koi
  preference nahi banti (sahi jawab ko yaad banana matlab nahi rakhta).
- Feedback delete ho aur wahi correction abhi memory me ho to woh
  memory bhi mit ti hai — mitaya hua sudhaar chupke se istemal nahi
  hota.
Text fields PII-masked store hote hain, sab kuch owner-scoped hai.
Roz ka creation cap hai (usage counter), seema paar 429.
"""

import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.brain import Feedback, MemoryConsent
from app.models.user import User
from app.repositories.feedback_repo import FeedbackRepository
from app.repositories.memory_repo import MemoryRepository
from app.repositories.usage_repo import UsageRepository
from app.schemas.feedback import FeedbackCreate
from app.services.emergency_text import looks_like_emergency
from app.services.text_safety import mask_pii

LEARNING_KEY_PREFIX = "feedback_correction_"


def learning_key(route: Optional[str]) -> str:
    return f"{LEARNING_KEY_PREFIX}{route or 'general'}"


class FeedbackService:
    def __init__(self, repo: Optional[FeedbackRepository] = None):
        self.repo = repo or FeedbackRepository()

    def create_feedback(
        self, db: Session, user: User, payload: FeedbackCreate
    ) -> tuple[Feedback, list[str], bool, Optional[str]]:
        """(feedback, pii_masked, learning_applied, learning_note)."""
        settings = get_settings()
        count = UsageRepository().increment_and_get_count(
            db,
            user_id=user.id,
            day=datetime.now(timezone.utc).date(),
            key="feedback_daily",
        )
        if count > settings.MAX_FEEDBACK_PER_USER_PER_DAY:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "RATE_LIMITED",
                    "message": "Aaj ke feedback ki seema poori ho gayi.",
                },
            )
        masked_kinds: list[str] = []

        def masked(text: Optional[str]) -> Optional[str]:
            if text is None:
                return None
            value, kinds = mask_pii(text.strip())
            for kind in kinds:
                if kind not in masked_kinds:
                    masked_kinds.append(kind)
            return value or None

        feedback = Feedback(
            user_id=user.id,
            verdict=payload.verdict,
            route=payload.route,
            user_message=masked(payload.user_message),
            assistant_response=masked(payload.assistant_response),
            correction=masked(payload.correction),
            reason=masked(payload.reason),
        )
        db.add(feedback)
        db.commit()
        db.refresh(feedback)
        applied, note = self._apply_learning(db, user, feedback)
        return feedback, masked_kinds, applied, note

    def _apply_learning(
        self, db: Session, user: User, feedback: Feedback
    ) -> tuple[bool, Optional[str]]:
        """Correction ko consent-wali preference memory me dalo.

        Koi bhi rukawat (consent band, emergency text, memory limit)
        feedback ko fail nahi karti — sirf learning_applied=False aur
        wajah wapas jati hai.
        """
        if feedback.verdict != "incorrect":
            return False, (
                "Sahi feedback eval record me gaya; isse koi preference "
                "nahi bani aur koi model train nahi hua."
            )
        lesson = (feedback.correction or feedback.reason or "").strip()
        if not lesson:
            return False, "Correction/reason khaali tha, seekhne ko kuch nahi mila."
        if looks_like_emergency(lesson) or looks_like_emergency(
            feedback.user_message or ""
        ):
            return False, (
                "Emergency wali baat memory me store nahi hoti; pehle "
                "112 par madad (ambulance ke liye 108), seekhna baad me."
            )
        consent = db.get(MemoryConsent, user.id)
        if consent is None or not consent.memory_enabled:
            return False, (
                "Memory consent band hai, isliye correction yaad me "
                "nahi gaya; feedback sirf eval record hai. Consent "
                "chalu karne par agli correction se seekhna shuru hoga."
            )
        from app.schemas.memory import MemoryCreate
        from app.services.memory_service import MemoryService

        route = feedback.route or "general"
        value = f"User sudhaar ({route}): {lesson}"
        if feedback.user_message:
            value += f" | Sawal tha: {feedback.user_message}"
        try:
            MemoryService().upsert_memory(
                db,
                user,
                MemoryCreate(
                    kind="preference",
                    key=learning_key(feedback.route),
                    value=value[:2000],
                    source="user",
                ),
            )
        except HTTPException:
            db.rollback()
            return False, (
                "Correction memory me save nahi ho paya (seema/consent); "
                "feedback eval record me surakshit hai."
            )
        return True, (
            "Correction tumhari consent-wali yaad me gaya hai; agli baar "
            f"{route} wale kaam me ye preference/context bankar istemal "
            "hoga. Koi model train nahi hua hai."
        )

    def list_feedback(
        self, db: Session, user: User, limit: int = 200, offset: int = 0
    ) -> List[Feedback]:
        return self.repo.list_feedback(
            db, user.id, limit=max(1, min(limit, 1000)), offset=max(0, offset)
        )

    def get_feedback(
        self, db: Session, user: User, feedback_id: uuid.UUID
    ) -> Optional[Feedback]:
        return self.repo.get_feedback(db, user.id, feedback_id)

    def delete_feedback(
        self, db: Session, user: User, feedback_id: uuid.UUID
    ) -> bool:
        feedback = self.repo.get_feedback(db, user.id, feedback_id)
        if feedback is None:
            return False
        # Wahi correction abhi learning memory me ho to woh bhi mitao:
        # mitaya feedback chupke se behavior na badalta rahe. Nayi
        # correction purani ko badal chuki ho to nayi wali bachi rahegi
        # (value me is feedback ka lesson mile tabhi mit ti hai).
        lesson = (feedback.correction or feedback.reason or "").strip()
        if feedback.verdict == "incorrect" and lesson:
            memory_repo = MemoryRepository()
            memory = memory_repo.get_by_key(
                db, user.id, "preference", learning_key(feedback.route)
            )
            if memory is not None and lesson in memory.value:
                memory_repo.delete_memory(db, user.id, memory.id)
        deleted = self.repo.delete_feedback(db, user.id, feedback_id)
        if deleted:
            db.commit()
        else:
            db.rollback()
        return deleted

    def export_eval(
        self, db: Session, user: User, limit: int = 1000, offset: int = 0
    ) -> dict:
        """Eval export, purane-se-naya kram me. Page kata ho to
        truncated=True aur total saaf dikhta hai — aadha export poora
        kabhi nahi dikhaya jata."""
        limit = max(1, min(limit, 1000))
        offset = max(0, offset)
        total = self.repo.count_feedback(db, user.id)
        items = [
            {
                "id": row.id,
                "verdict": row.verdict,
                "route": row.route,
                "user_message": row.user_message,
                "assistant_response": row.assistant_response,
                "correction": row.correction,
                "reason": row.reason,
                "created_at": row.created_at,
            }
            for row in self.repo.list_feedback(
                db, user.id, limit=limit, offset=offset, oldest_first=True
            )
        ]
        return {
            "count": len(items),
            "total": total,
            "truncated": offset + len(items) < total,
            "items": items,
        }
