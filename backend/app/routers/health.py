from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.services.health_service import HealthService

router = APIRouter(tags=["health"])


def get_health_service() -> HealthService:
    return HealthService()


@router.api_route("/health", methods=["GET", "HEAD"])
def health_check():
    """Process up check. Also reports AI provider state so a mock provider
    is never mistaken for a real model (provider names only, no secrets).
    Brain block: kaunsa provider hai, mock hai ya asli model, fallback
    kitni baar hua, aur eval score uplabdh ho to wo bhi."""
    from app.ai.brain_route import brain_health

    settings = get_settings()
    return {
        "status": "ok",
        "ai_provider": settings.AI_PROVIDER,
        "ai_provider_is_mock": settings.AI_PROVIDER == "mock",
        "ai_runtime_enabled": settings.AI_RUNTIME_ENABLED,
        "ai_runtime_provider": settings.AI_RUNTIME_PROVIDER,
        "ai_runtime_is_mock": settings.AI_RUNTIME_ENABLED
        and settings.AI_RUNTIME_PROVIDER == "mock",
        "brain": brain_health(settings),
        # Integrations haalat: provider naam + juda hai ya nahi.
        # Secret/key/host kabhi nahi.
        "integrations": {
            "email_provider": settings.EMAIL_PROVIDER,
            "email_configured": settings.email_configured,
            "booking_provider": settings.BOOKING_PROVIDER,
            "booking_configured": settings.booking_configured,
        },
        # Unique features haalat: core juda hai ya nahi, form
        # encryption key set hai ya nahi. Secret/key kabhi nahi;
        # core na ho to woh feature imaandaar 503 deta hai.
        "unique": _unique_health(settings),
        # Calendar haalat: feature chalu hai, samay Asia/Calcutta se
        # samjha jata hai, due notification worker/internal job se
        # banti hai. Asli payment kabhi nahi hota. Secret kabhi nahi.
        "calendar": {
            "reminders_enabled": True,
            "bills_enabled": True,
            "timezone": "Asia/Calcutta",
            "due_notifications": "internal_worker_loop",
            "payment_execution": False,
        },
        # Travel haalat: plan/options/compare chalu hai, options
        # frontend capture se aate hain. Asal booking/payment juda
        # hi nahi hai — booking-attempt imaandaar not_configured
        # deta hai. Secret kabhi nahi.
        "travel": {
            "plans_enabled": True,
            "options_source": "frontend_capture",
            "booking_status": "not_configured",
            "booking_execution": False,
            "payment_execution": False,
            "timezone": "Asia/Calcutta",
        },
        # Awaaz haalat: kaunsa STT/TTS provider chuna hai, Gemini/
        # Inworld/ElevenLabs key set hai ya nahi (sirf bool), aur sunna/bolna
        # asal me taiyaar hai ya nahi. Key/secret kabhi nahi; cloud
        # provider chuna ho aur key na ho to ready imaandaari se
        # false dikhega.
        "voice": _voice_health(settings),
    }


def _voice_health(settings) -> dict:
    from app.services.local_voice import engine_from_settings

    status = engine_from_settings(settings).status()
    return {
        "enabled": status.enabled,
        "stt_provider": status.stt_provider,
        "tts_provider": status.output_provider,
        "processing": status.processing,
        "inworld_configured": settings.inworld_configured,
        "elevenlabs_configured": settings.elevenlabs_configured,
        "gemini_configured": settings.gemini_configured,
        "transcription_ready": status.transcription_ready,
        "playback_ready": status.playback_ready,
    }


def _unique_health(settings) -> dict:
    from app.services import unique_core_adapter as core_adapter

    available = core_adapter.availability()
    return {
        "review_trust_core_available": available["review_trust"],
        "price_guardian_core_available": available["price_guardian"],
        "form_saathi_template_core_available": available[
            "form_saathi_template"
        ],
        "form_saathi_generic_fields_available": True,
        "form_saathi_encryption_configured": (
            settings.form_saathi_encryption_configured
        ),
        "study_learning_mode": "rules_fallback",
        "study_model_trained": False,
    }


@router.api_route("/health/ready", methods=["GET", "HEAD"])
def readiness(
    db: Session = Depends(get_db),
    health_service: HealthService = Depends(get_health_service),
):
    """Database/schema readiness only; does not spend model/speech quota."""
    try:
        ready = health_service.check_db(db) and health_service.health_repo.schema_ready(db)
    except Exception:
        ready = False
    if not ready:
        raise HTTPException(status_code=503, detail="Service is not ready")
    return {"status": "ready"}


@router.api_route("/health/db", methods=["GET", "HEAD"])
def db_health_check(
    db: Session = Depends(get_db),
    health_service: HealthService = Depends(get_health_service),
):
    """Database connectivity check (runs SELECT 1)."""
    try:
        is_alive = health_service.check_db(db)
        if not is_alive:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database ping failed",
            )
        return {"status": "ok", "db": "connected"}
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from None
