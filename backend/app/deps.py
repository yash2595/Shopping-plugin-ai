from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.ai.contracts import AIProvider
from app.ai.mock import MockProvider
from app.db import get_db
from app.models.user import User
from app.repositories.context_repo import ContextRepository
from app.repositories.review_repo import ReviewRepository
from app.repositories.usage_repo import UsageRepository
from app.services.alert_service import AlertService
from app.services.brain_routing_service import BrainRouter, get_brain_router
from app.services.feedback_service import FeedbackService
from app.services.memory_service import MemoryService
from app.services.auth_service import AuthService
from app.services.chat_service import ChatService
from app.services.context_service import ContextService
from app.services.maintenance_service import MaintenanceService
from app.services.notification_service import NotificationService
from app.services.observation_service import ObservationService
from app.services.review_service import ReviewService
from app.services.review_verdict_service import ReviewVerdictService
from app.services.session_service import SessionService
from app.services.snapshot_service import SnapshotService
from app.services.workflow_service import WorkflowService
from app.services.integration_service import IntegrationService
from app.services.unique_service import UniqueService
from app.services.calendar_service import CalendarService
from app.services.travel_service import TravelService
from app.services.parity_service import ParityService

bearer_scheme = HTTPBearer(auto_error=False)


def get_context_repo() -> ContextRepository:
    return ContextRepository()


def get_context_service() -> ContextService:
    return ContextService()


def get_review_repo() -> ReviewRepository:
    return ReviewRepository()


def get_review_service() -> ReviewService:
    return ReviewService()


def get_review_verdict_service() -> ReviewVerdictService:
    return ReviewVerdictService()


def get_usage_repo() -> UsageRepository:
    return UsageRepository()


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_session_service() -> SessionService:
    return SessionService()


def get_observation_service() -> ObservationService:
    return ObservationService()


def get_snapshot_service() -> SnapshotService:
    return SnapshotService()


def get_chat_service() -> ChatService:
    return ChatService()


def get_alert_service() -> AlertService:
    return AlertService()


def get_notification_service() -> NotificationService:
    return NotificationService()


def get_maintenance_service() -> MaintenanceService:
    return MaintenanceService()


def get_memory_service() -> MemoryService:
    return MemoryService()


def get_feedback_service() -> FeedbackService:
    return FeedbackService()


def get_workflow_service() -> WorkflowService:
    return WorkflowService()


def get_integration_service() -> IntegrationService:
    return IntegrationService()


def get_unique_service() -> UniqueService:
    return UniqueService()


def get_calendar_service() -> CalendarService:
    return CalendarService()


def get_travel_service() -> TravelService:
    return TravelService()


def get_parity_service() -> ParityService:
    return ParityService()


def get_brain_router_dep() -> BrainRouter:
    return get_brain_router()


def create_ai_provider() -> AIProvider:
    from app.config import get_settings
    settings = get_settings()
    if settings.AI_PROVIDER.lower() == "gemini":
        from app.ai.gemini import GeminiProvider
        return GeminiProvider()
    return MockProvider()


def get_ai_provider(request: Request) -> AIProvider:
    return request.app.state.ai_provider


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
) -> User:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = auth_service.authenticate_token(db, credentials.credentials)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
