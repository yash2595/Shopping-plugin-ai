from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import bearer_scheme, get_auth_service, get_current_user
from app.models.user import User
from app.repositories.usage_repo import UsageRepository
from app.schemas.auth import EraseShoppingData, RegisterResponse, UsageRead
from app.services.auth_service import AuthService

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.get("/privacy")
def privacy_notice(response: Response):
    config = get_settings()
    response.headers["Cache-Control"] = "no-store"
    return {
        "operator_name": config.PRIVACY_OPERATOR_NAME or None,
        "contact_email": config.PRIVACY_CONTACT_EMAIL or None,
        "operator_setup_complete": bool(
            config.PRIVACY_OPERATOR_NAME and config.PRIVACY_CONTACT_EMAIL
        ),
        "purpose": "Vaani, a universal Hinglish voice companion for roz ke kaam: user-requested browser navigation, shopping and product comparisons, forms, reminders and bills, email drafts, travel plans and saved shortcuts",
        "collected": [
            "spoken request transcripts",
            "selected product URLs and facts",
            "shopping preferences",
            "consent-gated memory you ask Vaani to keep",
            "reminders, bills, travel plans and email drafts you create",
            "saved shortcuts, scheduled tasks and site permission rules",
            "form and study session answers you confirm",
            "anonymous or signed-in identity",
            "usage counters",
        ],
        "not_collected": [
            "retailer passwords",
            "retailer cookies",
            "payment fields",
            "camera video",
        ],
        "voice_stt_provider": config.AI_STT_PROVIDER,
        "voice_output_provider": config.AI_VOICE_OUTPUT_PROVIDER,
        "inworld_receives_audio": config.AI_STT_PROVIDER == "inworld",
        "inworld_receives_reply_text": config.AI_VOICE_OUTPUT_PROVIDER == "inworld",
        "gemini_receives_audio": config.AI_STT_PROVIDER == "gemini",
        "gemini_receives_reply_text": config.AI_VOICE_OUTPUT_PROVIDER == "gemini",
        "elevenlabs_receives_audio": config.AI_STT_PROVIDER == "elevenlabs",
        "elevenlabs_receives_reply_text": config.AI_VOICE_OUTPUT_PROVIDER == "elevenlabs",
        "analysis_provider": config.AI_RUNTIME_PROVIDER,
        "legacy_analysis_provider": config.AI_PROVIDER,
        "cloud_fallback_enabled": config.AI_RUNTIME_PROVIDER == "local"
        and config.AI_LOCAL_FALLBACK == "cloud",
        "retention_days": {
            "messages": config.MESSAGE_RETENTION_DAYS,
            "snapshots": config.SNAPSHOT_RETENTION_DAYS,
            "sessions_and_ai_checkpoints_after_inactivity": config.SESSION_INACTIVE_RETENTION_DAYS,
            "review_summaries": config.REVIEW_SUMMARY_RETENTION_DAYS,
            "notifications": config.NOTIFICATION_RETENTION_DAYS,
            "usage": config.USAGE_RETENTION_DAYS,
        },
        "retention_cleanup": "configured_worker_schedule"
        if config.RETENTION_CLEANUP_INTERVAL_SECONDS
        else "external_scheduler_required",
        "deletion": "Authenticated DELETE /v1/auth/data with explicit confirmation removes your shopping records, memory and feedback, workflows, form/study sessions, reminders, bills, travel plans, email drafts, appointment requests, knowledge embeddings, saved shortcuts, scheduled tasks, site permission rules and consent history. Identity and quota counters remain; backups and external providers have separate retention.",
        "account_deletion": "Authenticated DELETE /v1/privacy/account with confirmation DELETE_MY_ACCOUNT deletes the Vaani account itself: identity, auth tokens, external identity link, usage counters, consent and consent history, memory, feedback, workflows, sessions, snapshots, alerts, notifications, context, review summaries, reminders, bills, travel plans, email drafts, appointment requests, knowledge embeddings, saved shortcuts, scheduled tasks, site permission rules and form/study sessions. Shared catalogue listings and other users are not deleted. This does not delete your account at an external identity provider; signing in again with the same external identity may create a fresh, empty Vaani account.",
        "data_export": "Authenticated GET /v1/privacy/export downloads your own account data as JSON, with per-section caps and truncated flags when a cap is hit. Token hashes and internal secrets are never exported.",
        "consent_history": "Memory consent grants and revocations are kept as an append-only record you can read at GET /v1/privacy/consent-events. Turning memory consent off stops memory use; delete_existing=true also deletes stored memories.",
        "consent_off_cleanup": "POST /v1/memory/consent with memory_enabled=false stops stored memories from being used; adding delete_existing=true deletes them at the same time.",
        "audio_storage": "Speech routes process audio in memory without saving recordings; a selected cloud speech provider (Gemini/Inworld/ElevenLabs) receives the audio or reply text only when that provider is configured",
        "payments_enabled": False,
        "compliance_status": "Technical processing notice; operator contacts and deployment-specific legal review remain required",
    }


@router.get("/usage", response_model=UsageRead)
def own_usage(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    config = get_settings()
    now = datetime.now(timezone.utc)
    repo = UsageRepository()
    ai = repo.get_count(db, current_user.id, now.date(), "ai_daily")
    speech = repo.get_count(db, current_user.id, now.date(), "speech_daily")
    return UsageRead(
        day=now.date(),
        resets_at=datetime.combine(
            now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc
        ),
        ai_requests=ai,
        ai_limit=config.MAX_AI_CALLS_PER_USER_PER_DAY,
        ai_remaining=max(0, config.MAX_AI_CALLS_PER_USER_PER_DAY - ai),
        speech_requests=speech,
        speech_limit=config.MAX_SPEECH_CALLS_PER_USER_PER_DAY,
        speech_remaining=max(0, config.MAX_SPEECH_CALLS_PER_USER_PER_DAY - speech),
        processing_provider=config.AI_RUNTIME_PROVIDER,
        cloud_fallback_enabled=config.AI_RUNTIME_PROVIDER == "local"
        and config.AI_LOCAL_FALLBACK == "cloud",
    )


@router.delete("/data", status_code=204, response_class=Response)
def erase_own_shopping_data(
    data: EraseShoppingData,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
):
    auth_service.erase_shopping_data(db, current_user.id)
    return Response(status_code=204)


@router.post(
    "/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED
)
def register_anonymous_user(
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
):
    """Create an anonymous user and return an opaque bearer token."""
    settings = get_settings()
    if settings.AUTH_MODE == "oidc" or (
        settings.ENV == "production" and not settings.ALLOW_ANONYMOUS_REGISTRATION
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ANONYMOUS_REGISTRATION_DISABLED",
                "message": "Anonymous registration is disabled in this environment.",
            },
        )
    raw_token, expires_at = auth_service.register_anonymous_user(db)
    return RegisterResponse(
        access_token=raw_token,
        token_type="bearer",
        expires_at=expires_at,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def logout(
    current_user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
):
    """Revoke the authenticated bearer token, including access to owned chat routes."""
    auth_service.revoke_token(db, credentials.credentials)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
