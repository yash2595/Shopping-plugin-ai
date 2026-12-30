"""Privacy service: consent record, data export, account delete.

Teen kaam, teeno sirf apne (authenticated) user par:
- Consent events: append-only record padhna (likhna memory service
  consent badlaav ke saath ek hi transaction me karta hai).
- Data export: apna saara data ek JSON me, har section par cap aur
  imaandaar truncated flag ke saath. Token hash / lease token jaise
  raaz kabhi export nahi hote — field allowlist se banta hai.
- Account delete: identity samet sab owner rows ek hi transaction me
  mit ti hain. Shared catalogue (listings) nahi mit ti, dusre user ka
  data bilkul nahi chhuta. Bahari identity provider ka account hum
  nahi mita sakte — ye seema jawab me saaf likhi jati hai.
"""

import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, Optional, Sequence

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.alert import AlertNotification, PriceAlert
from app.models.brain import Feedback, MemoryConsent, UserMemory
from app.models.context import RejectedProduct, ShoppingContext
from app.models.knowledge import KnowledgeEmbedding
from app.models.privacy import CONSENT_TYPES, ConsentEvent
from app.models.product import Listing, PriceObservation, ProductSnapshot
from app.models.review import ReviewSummary
from app.models.session import (
    AIConversation,
    AIDispatch,
    AIEvent,
    Message,
)
from app.models.session import (
    Session as ChatSession,
)
from app.models.usage import UsageCounter
from app.models.user import AuthToken, ExternalIdentity, User
from app.models.workflow import (
    WorkflowPendingAction,
    WorkflowRun,
    WorkflowToolContext,
)
from app.models.integration import (
    AppointmentRequest,
    BookingAttempt,
    EmailDraft,
    EmailSendAttempt,
    IntegrationAuditEvent,
)
from app.models.unique import FormSaathiSession, StudySession
from app.models.calendar import Bill, Reminder
from app.models.travel import TravelPlan
from app.models.parity import (
    SavedShortcut,
    ScheduledBrowserTask,
    SitePermissionRule,
)
from app.repositories.privacy_repo import PrivacyRepository

EXPORT_DEFAULT_LIMIT = 500
EXPORT_MAX_LIMIT = 1000
# Ek text field isse lamba ho to export me kat kar aayega aur section
# truncated mark hoga — chupchaap aadha data kabhi nahi.
EXPORT_MAX_TEXT_CHARS = 20_000

ACCOUNT_DELETE_NOTICE = (
    "Your Vaani account and its data in this service were deleted. "
    "This does not delete your account at an external identity "
    "provider; signing in again with the same external identity may "
    "create a fresh, empty Vaani account. Backups and external "
    "providers keep data under their own retention."
)


class PrivacyService:
    def __init__(self, repo: Optional[PrivacyRepository] = None):
        self.repo = repo or PrivacyRepository()
        self._text_truncated = False

    # -- consent record --------------------------------------------------
    def record_consent_event(self, db: Session, user_id: uuid.UUID, **kwargs):
        """Aage ke consent types (cloud/capture) ke liye ek hi raasta.
        Commit caller ka kaam hai."""
        consent_type = kwargs.get("consent_type")
        if consent_type not in CONSENT_TYPES:
            raise ValueError(f"Unknown consent type: {consent_type!r}")
        return self.repo.record_event(db, user_id, **kwargs)

    def list_consent_events(
        self,
        db: Session,
        user: User,
        *,
        limit: int,
        offset: int,
        consent_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        page, total = self.repo.list_events(
            db,
            user.id,
            limit=limit,
            offset=offset,
            consent_type=consent_type,
        )
        return {
            "items": [self._consent_event_dict(event) for event in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(page) < total,
        }

    @staticmethod
    def _consent_event_dict(event: ConsentEvent) -> Dict[str, Any]:
        return {
            "id": event.id,
            "consent_type": event.consent_type,
            "action": event.action,
            "previous_enabled": event.previous_enabled,
            "new_enabled": event.new_enabled,
            "delete_existing": event.delete_existing,
            "deleted_count": event.deleted_count,
            "source": event.source,
            "policy_version": event.policy_version,
            "created_at": event.created_at,
        }

    # -- account delete ----------------------------------------------------
    def delete_account(self, db: Session, user_id: uuid.UUID) -> Dict[str, int]:
        """Poora account identity samet mitao — ek transaction, ya sab
        ya kuch nahi. Sirf is user ki rows; shared listings aur dusre
        users bilkul safe. Mit ti rows ki ginti table ke naam se wapas."""
        own_contexts = select(ShoppingContext.id).where(
            ShoppingContext.user_id == user_id
        )
        # FK bachche pehle, maa-baap baad me. Har shart owner-scoped hai.
        plan = [
            (
                "review_summaries",
                delete(ReviewSummary).where(
                    ReviewSummary.summary["owner_id"].astext == str(user_id)
                ),
            ),
            (
                "consent_events",
                delete(ConsentEvent).where(ConsentEvent.user_id == user_id),
            ),
            (
                "memory_consents",
                delete(MemoryConsent).where(MemoryConsent.user_id == user_id),
            ),
            ("user_memories", delete(UserMemory).where(UserMemory.user_id == user_id)),
            ("feedback", delete(Feedback).where(Feedback.user_id == user_id)),
            (
                "knowledge_embeddings",
                delete(KnowledgeEmbedding).where(
                    KnowledgeEmbedding.user_id == user_id
                ),
            ),
            (
                "workflow_pending_actions",
                delete(WorkflowPendingAction).where(
                    WorkflowPendingAction.user_id == user_id
                ),
            ),
            (
                "workflow_tool_contexts",
                delete(WorkflowToolContext).where(
                    WorkflowToolContext.user_id == user_id
                ),
            ),
            (
                "workflow_runs",
                delete(WorkflowRun).where(WorkflowRun.user_id == user_id),
            ),
            # Integrations: audit/attempts pehle, draft/request baad me
            # (FK bachche pehle). Confirm token hash draft ke saath mita.
            (
                "integration_audit_events",
                delete(IntegrationAuditEvent).where(
                    IntegrationAuditEvent.user_id == user_id
                ),
            ),
            (
                "email_send_attempts",
                delete(EmailSendAttempt).where(
                    EmailSendAttempt.user_id == user_id
                ),
            ),
            (
                "email_drafts",
                delete(EmailDraft).where(EmailDraft.user_id == user_id),
            ),
            (
                "booking_attempts",
                delete(BookingAttempt).where(
                    BookingAttempt.user_id == user_id
                ),
            ),
            (
                "appointment_requests",
                delete(AppointmentRequest).where(
                    AppointmentRequest.user_id == user_id
                ),
            ),
            # Form/study: encrypted PII samet poori row mit ti hai.
            # Form pehle (study FK), study feedback se pehle.
            (
                "form_saathi_sessions",
                delete(FormSaathiSession).where(
                    FormSaathiSession.user_id == user_id
                ),
            ),
            (
                "study_sessions",
                delete(StudySession).where(StudySession.user_id == user_id),
            ),
            # Parity: schedule pehle (shortcut FK), phir shortcut
            # aur site rule. Workflow FK SET NULL hai, par saaf
            # kram yahi hai ki pehle ye mitte hain.
            (
                "scheduled_browser_tasks",
                delete(ScheduledBrowserTask).where(
                    ScheduledBrowserTask.user_id == user_id
                ),
            ),
            (
                "saved_shortcuts",
                delete(SavedShortcut).where(
                    SavedShortcut.user_id == user_id
                ),
            ),
            (
                "site_permission_rules",
                delete(SitePermissionRule).where(
                    SitePermissionRule.user_id == user_id
                ),
            ),
            # Travel plan pehle: uska reminder/bill FK hai, plan
            # mitne ke baad reminder/bill apni baari par mitte hain.
            # Confirm token hash plan ke saath hi mita.
            (
                "travel_plans",
                delete(TravelPlan).where(TravelPlan.user_id == user_id),
            ),
            (
                "reminders",
                delete(Reminder).where(Reminder.user_id == user_id),
            ),
            ("bills", delete(Bill).where(Bill.user_id == user_id)),
            (
                "alert_notifications",
                delete(AlertNotification).where(AlertNotification.user_id == user_id),
            ),
            ("price_alerts", delete(PriceAlert).where(PriceAlert.user_id == user_id)),
            (
                "rejected_products",
                delete(RejectedProduct).where(
                    RejectedProduct.context_id.in_(own_contexts)
                ),
            ),
            (
                "shopping_contexts",
                delete(ShoppingContext).where(ShoppingContext.user_id == user_id),
            ),
            (
                "price_observations",
                delete(PriceObservation).where(PriceObservation.user_id == user_id),
            ),
            (
                "product_snapshots",
                delete(ProductSnapshot).where(ProductSnapshot.user_id == user_id),
            ),
            ("ai_dispatches", delete(AIDispatch).where(AIDispatch.user_id == user_id)),
            ("ai_events", delete(AIEvent).where(AIEvent.user_id == user_id)),
            (
                "ai_conversations",
                delete(AIConversation).where(AIConversation.user_id == user_id),
            ),
            ("messages", delete(Message).where(Message.user_id == user_id)),
            ("sessions", delete(ChatSession).where(ChatSession.user_id == user_id)),
            (
                "usage_counters",
                delete(UsageCounter).where(UsageCounter.user_id == user_id),
            ),
            ("auth_tokens", delete(AuthToken).where(AuthToken.user_id == user_id)),
            (
                "external_identities",
                delete(ExternalIdentity).where(ExternalIdentity.user_id == user_id),
            ),
            ("users", delete(User).where(User.id == user_id)),
        ]
        counts: Dict[str, int] = {}
        try:
            locked = db.execute(
                select(User.id).where(User.id == user_id).with_for_update()
            ).scalar_one_or_none()
            if locked is None:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={
                        "code": "account_not_found",
                        "message": "Account not found.",
                    },
                )
            for table, stmt in plan:
                counts[table] = db.execute(stmt).rowcount or 0
            db.commit()
        except HTTPException:
            raise
        except Exception:
            # Beech me kuch bhi bigde to poora delete wapas — aadha
            # mita account kabhi nahi bachega.
            db.rollback()
            raise
        db.expire_all()
        return counts

    # -- data export -------------------------------------------------------
    def export_user_data(
        self, db: Session, user: User, *, limit: int = EXPORT_DEFAULT_LIMIT
    ) -> Dict[str, Any]:
        limit = max(1, min(limit, EXPORT_MAX_LIMIT))
        uid = user.id
        sections: Dict[str, Any] = {}

        def add(name, stmt, serialize, scalars=True):
            sections[name] = self._section(db, stmt, limit, serialize, scalars)

        add(
            "external_identities",
            select(ExternalIdentity)
            .where(ExternalIdentity.user_id == uid)
            .order_by(ExternalIdentity.issuer, ExternalIdentity.subject),
            lambda r: self._row(r, ("issuer", "subject")),
        )
        # Token metadata sirf — token_hash kabhi nahi.
        add(
            "auth_tokens",
            select(AuthToken)
            .where(AuthToken.user_id == uid)
            .order_by(AuthToken.created_at, AuthToken.id),
            lambda r: self._row(r, ("id", "created_at", "expires_at", "revoked_at")),
        )
        add(
            "consent_events",
            select(ConsentEvent)
            .where(ConsentEvent.user_id == uid)
            .order_by(ConsentEvent.created_at, ConsentEvent.id),
            lambda r: self._clean(self._consent_event_dict(r)),
        )
        add(
            "memories",
            select(UserMemory)
            .where(UserMemory.user_id == uid)
            .order_by(UserMemory.created_at, UserMemory.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "kind",
                    "key",
                    "value",
                    "source",
                    "created_at",
                    "updated_at",
                    "expires_at",
                    "last_used_at",
                ),
            ),
        )
        add(
            "shopping_contexts",
            select(ShoppingContext)
            .where(ShoppingContext.user_id == uid)
            .order_by(ShoppingContext.created_at, ShoppingContext.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "session_id",
                    "budget_max",
                    "currency",
                    "preferences",
                    "version",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "rejected_products",
            select(RejectedProduct)
            .join(
                ShoppingContext,
                RejectedProduct.context_id == ShoppingContext.id,
            )
            .where(ShoppingContext.user_id == uid)
            .order_by(RejectedProduct.created_at, RejectedProduct.id),
            lambda r: self._row(
                r, ("id", "context_id", "listing_id", "reason", "created_at")
            ),
        )
        add(
            "price_alerts",
            select(PriceAlert)
            .where(PriceAlert.user_id == uid)
            .order_by(PriceAlert.created_at, PriceAlert.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "listing_id",
                    "target_price",
                    "status",
                    "arm_count",
                    "triggered_at",
                    "triggered_price",
                    "version",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "alert_notifications",
            select(AlertNotification)
            .where(AlertNotification.user_id == uid)
            .order_by(AlertNotification.created_at, AlertNotification.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "alert_id",
                    "arm_count",
                    "kind",
                    "title",
                    "body",
                    "source_id",
                    "channel",
                    "status",
                    "payload",
                    "created_at",
                    "delivered_at",
                ),
            ),
        )
        add(
            "product_snapshots",
            select(ProductSnapshot, Listing)
            .join(Listing, ProductSnapshot.listing_id == Listing.id)
            .where(ProductSnapshot.user_id == uid)
            .order_by(ProductSnapshot.created_at, ProductSnapshot.id),
            lambda pair: {
                **self._row(
                    pair[0],
                    (
                        "id",
                        "listing_id",
                        "captured_price",
                        "availability",
                        "document_id",
                        "missing_fields",
                        "created_at",
                    ),
                ),
                "listing": self._row(
                    pair[1], ("retailer", "retailer_product_id", "title", "url")
                ),
            },
            scalars=False,
        )
        add(
            "price_observations",
            select(PriceObservation)
            .where(PriceObservation.user_id == uid)
            .order_by(PriceObservation.recorded_at, PriceObservation.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "listing_id",
                    "price",
                    "in_stock",
                    "source",
                    "captured_at",
                    "recorded_at",
                    "status",
                ),
            ),
        )
        add(
            "sessions",
            select(ChatSession)
            .where(ChatSession.user_id == uid)
            .order_by(ChatSession.created_at, ChatSession.id),
            lambda r: self._row(r, ("id", "title", "created_at", "updated_at")),
        )
        add(
            "messages",
            select(Message)
            .where(Message.user_id == uid)
            .order_by(Message.created_at, Message.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "session_id",
                    "role",
                    "content",
                    "kind",
                    "payload",
                    "request_id",
                    "created_at",
                ),
            ),
        )
        add(
            "ai_conversations",
            select(AIConversation)
            .where(AIConversation.user_id == uid)
            .order_by(AIConversation.updated_at, AIConversation.conversation_id),
            lambda r: self._row(
                r,
                (
                    "conversation_id",
                    "session_id",
                    "version",
                    "schema_version",
                    "checkpoint",
                    "public_reply",
                    "updated_at",
                ),
            ),
        )
        # lease_token / payload_hash raaz hain — allowlist me nahi hain.
        add(
            "ai_events",
            select(AIEvent)
            .where(AIEvent.user_id == uid)
            .order_by(AIEvent.conversation_id, AIEvent.event_id),
            lambda r: self._row(
                r,
                (
                    "conversation_id",
                    "event_id",
                    "session_id",
                    "expected_version",
                    "status",
                    "lease_until",
                    "result",
                ),
            ),
        )
        add(
            "ai_dispatches",
            select(AIDispatch)
            .where(AIDispatch.user_id == uid)
            .order_by(AIDispatch.dispatch_id),
            lambda r: self._row(
                r,
                (
                    "dispatch_id",
                    "conversation_id",
                    "session_id",
                    "kind",
                    "payload",
                    "origin",
                    "version",
                    "deadline_at",
                    "status",
                    "claim_id",
                    "claim_target",
                ),
            ),
        )
        add(
            "workflow_runs",
            select(WorkflowRun)
            .where(WorkflowRun.user_id == uid)
            .order_by(WorkflowRun.created_at, WorkflowRun.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "workflow_key",
                    "skill",
                    "intent",
                    "goal",
                    "status",
                    "pause_code",
                    "version",
                    "created_at",
                    "updated_at",
                ),
                json_fields={"state": "state_json"},
            ),
        )
        add(
            "workflow_tool_contexts",
            select(WorkflowToolContext)
            .where(WorkflowToolContext.user_id == uid)
            .order_by(WorkflowToolContext.created_at, WorkflowToolContext.id),
            lambda r: self._row(
                r,
                ("id", "workflow_run_id", "created_at", "updated_at"),
                json_fields={"context": "context_json"},
            ),
        )
        add(
            "workflow_pending_actions",
            select(WorkflowPendingAction)
            .where(WorkflowPendingAction.user_id == uid)
            .order_by(WorkflowPendingAction.created_at, WorkflowPendingAction.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "workflow_run_id",
                    "step_id",
                    "tool",
                    "status",
                    "detail",
                    "expires_at",
                    "reported_at",
                    "created_at",
                    "updated_at",
                ),
                json_fields={
                    "command": "command_json",
                    "result": "result_json",
                },
            ),
        )
        add(
            "review_summaries",
            select(ReviewSummary)
            .where(ReviewSummary.summary["owner_id"].astext == str(uid))
            .order_by(ReviewSummary.created_at, ReviewSummary.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "listing_id",
                    "reviews_hash",
                    "sample_size",
                    "average_rating_in_sample",
                    "summary",
                    "created_at",
                ),
            ),
        )
        add(
            "feedback",
            select(Feedback)
            .where(Feedback.user_id == uid)
            .order_by(Feedback.created_at, Feedback.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "verdict",
                    "route",
                    "user_message",
                    "assistant_response",
                    "correction",
                    "reason",
                    "created_at",
                ),
            ),
        )
        add(
            "usage_counters",
            select(UsageCounter)
            .where(UsageCounter.user_id == uid)
            .order_by(UsageCounter.day, UsageCounter.key),
            lambda r: self._row(r, ("id", "day", "key", "count")),
        )
        # Integrations: apna draft/request poora, attempts/audit masked
        # record ke saath. Confirm token hash kabhi export nahi.
        add(
            "email_drafts",
            select(EmailDraft)
            .where(EmailDraft.user_id == uid)
            .order_by(EmailDraft.created_at, EmailDraft.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "recipient_email",
                    "subject",
                    "body_text",
                    "status",
                    "content_hash",
                    "sent_at",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "email_send_attempts",
            select(EmailSendAttempt)
            .where(EmailSendAttempt.user_id == uid)
            .order_by(EmailSendAttempt.created_at, EmailSendAttempt.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "draft_id",
                    "idempotency_key",
                    "provider",
                    "status",
                    "provider_message_id",
                    "error_code",
                    "reason",
                    "confirmed_via",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "appointment_requests",
            select(AppointmentRequest)
            .where(AppointmentRequest.user_id == uid)
            .order_by(AppointmentRequest.created_at, AppointmentRequest.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "provider_name",
                    "reason",
                    "preferred_start",
                    "preferred_end",
                    "contact_phone",
                    "clinic_phone",
                    "notes",
                    "status",
                    "content_hash",
                    "confirmation_id",
                    "slot_start",
                    "slot_end",
                    "booked_at",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "booking_attempts",
            select(BookingAttempt)
            .where(BookingAttempt.user_id == uid)
            .order_by(BookingAttempt.created_at, BookingAttempt.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "appointment_request_id",
                    "idempotency_key",
                    "provider",
                    "status",
                    "confirmation_id",
                    "slot_start",
                    "slot_end",
                    "error_code",
                    "reason",
                    "confirmed_via",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "integration_audit_events",
            select(IntegrationAuditEvent)
            .where(IntegrationAuditEvent.user_id == uid)
            .order_by(IntegrationAuditEvent.created_at, IntegrationAuditEvent.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "action",
                    "outcome",
                    "target_id",
                    "recipient_masked",
                    "content_hash",
                    "content_length",
                    "provider",
                    "provider_message_id",
                    "error_code",
                    "confirmed_via",
                    "created_at",
                ),
            ),
        )

        # Form saathi: sirf masked metadata. Encrypted blob, pending
        # masked value aur plain PII export me kabhi nahi.
        add(
            "form_saathi_sessions",
            select(FormSaathiSession)
            .where(FormSaathiSession.user_id == uid)
            .order_by(
                FormSaathiSession.created_at, FormSaathiSession.id
            ),
            lambda r: {
                **self._row(
                    r,
                    (
                        "id",
                        "study_session_id",
                        "template_id",
                        "form_title",
                        "source_url",
                        "status",
                        "current_index",
                        "masked_answers",
                        "pending_field_id",
                        "ready_at",
                        "created_at",
                        "updated_at",
                    ),
                ),
                "fields": [
                    {
                        "field_id": f.get("field_id"),
                        "label": f.get("label"),
                        "field_type": f.get("field_type"),
                        "required": f.get("required"),
                    }
                    for f in (r.fields or [])
                    if isinstance(f, dict)
                ],
            },
        )
        # Study: masked varnan + plan; description_hash export nahi
        # (hash se varnan ka andaza/brute-force rokna hai).
        add(
            "study_sessions",
            select(StudySession)
            .where(StudySession.user_id == uid)
            .order_by(StudySession.created_at, StudySession.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "title",
                    "description_masked",
                    "source_url",
                    "fields",
                    "plan",
                    "learning_mode",
                    "model_trained",
                    "status",
                    "feedback_id",
                    "memory_linked",
                    "created_at",
                    "updated_at",
                ),
            ),
        )

        # Calendar: reminder/bill apna data hai, poora export hota
        # hai. Dedupe/claim marker internal hai, export nahi.
        add(
            "reminders",
            select(Reminder)
            .where(Reminder.user_id == uid)
            .order_by(Reminder.created_at, Reminder.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "title",
                    "remind_at",
                    "recurrence",
                    "note",
                    "status",
                    "next_remind_at",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "bills",
            select(Bill)
            .where(Bill.user_id == uid)
            .order_by(Bill.created_at, Bill.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "name",
                    "kind",
                    "amount_inr",
                    "due_date",
                    "recurrence",
                    "note",
                    "status",
                    "paid_at",
                    "created_at",
                    "updated_at",
                ),
            ),
        )

        # Travel: plan apna data hai, poora export hota hai.
        # Confirm token hash kabhi export nahi hota.
        add(
            "travel_plans",
            select(TravelPlan)
            .where(TravelPlan.user_id == uid)
            .order_by(TravelPlan.created_at, TravelPlan.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "mode",
                    "origin",
                    "destination",
                    "travel_date",
                    "return_date",
                    "travellers",
                    "nights",
                    "budget_inr",
                    "status",
                    "options",
                    "selected_option",
                    "reminder_id",
                    "bill_id",
                    "created_at",
                    "updated_at",
                ),
            ),
        )

        # Parity: shortcut/schedule/site rule apna data hai, poora
        # export hota hai. Claim marker internal hai, export nahi.
        add(
            "saved_shortcuts",
            select(SavedShortcut)
            .where(SavedShortcut.user_id == uid)
            .order_by(SavedShortcut.created_at, SavedShortcut.id),
            lambda r: self._row(
                r,
                (
                    "id",
                    "name",
                    "trigger_phrase",
                    "goal",
                    "skill",
                    "intent",
                    "dangerous_action",
                    "steps_json",
                    "has_dangerous_step",
                    "run_count",
                    "last_run_at",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "scheduled_browser_tasks",
            select(ScheduledBrowserTask)
            .where(ScheduledBrowserTask.user_id == uid)
            .order_by(
                ScheduledBrowserTask.created_at, ScheduledBrowserTask.id
            ),
            lambda r: self._row(
                r,
                (
                    "id",
                    "title",
                    "goal",
                    "skill",
                    "intent",
                    "dangerous_action",
                    "steps_json",
                    "has_dangerous_step",
                    "recurrence",
                    "run_at",
                    "next_run_at",
                    "timezone_name",
                    "status",
                    "last_run_at",
                    "last_result",
                    "run_count",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
        add(
            "site_permission_rules",
            select(SitePermissionRule)
            .where(SitePermissionRule.user_id == uid)
            .order_by(
                SitePermissionRule.created_at, SitePermissionRule.id
            ),
            lambda r: self._row(
                r,
                (
                    "id",
                    "host",
                    "permission",
                    "note",
                    "created_at",
                    "updated_at",
                ),
            ),
        )

        # Knowledge embeddings: document text + source export hota hai,
        # vector array nahi (woh derived number hai, padhne layak data
        # nahi; doc_text se dobara ban sakta hai). Pehle ye section hi
        # nahi tha — stored document text export se gayab rehta tha.
        add(
            "knowledge_embeddings",
            select(KnowledgeEmbedding)
            .where(KnowledgeEmbedding.user_id == uid)
            .order_by(
                KnowledgeEmbedding.created_at, KnowledgeEmbedding.id
            ),
            lambda r: self._row(
                r,
                (
                    "id",
                    "source_type",
                    "source_id",
                    "listing_id",
                    "title",
                    "doc_text",
                    "source",
                    "captured_at",
                    "embedding_model",
                    "embedding_dim",
                    "created_at",
                    "updated_at",
                ),
            ),
        )

        consent = db.get(MemoryConsent, uid)
        truncated = [name for name, section in sections.items() if section["truncated"]]
        return {
            "export_format_version": 1,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "profile": {
                "id": str(user.id),
                "is_anonymous": user.is_anonymous,
                "created_at": self._clean(user.created_at),
            },
            "memory_consent": (
                {
                    "memory_enabled": consent.memory_enabled,
                    "consented_at": self._clean(consent.consented_at),
                    "updated_at": self._clean(consent.updated_at),
                }
                if consent is not None
                else {
                    "memory_enabled": False,
                    "consented_at": None,
                    "updated_at": None,
                }
            ),
            "limits": {
                "max_rows_per_section": limit,
                "max_text_chars_per_field": EXPORT_MAX_TEXT_CHARS,
            },
            "truncated_sections": truncated,
            "sections": sections,
            "notes": [
                "Only your own account data is included.",
                "Token hashes and internal lease/claim secrets are never exported.",
                "Shared catalogue listings appear only as references on your rows.",
                "Data held by an external identity provider is not in this export.",
            ],
        }

    # -- export helpers ------------------------------------------------------
    def _section(
        self,
        db: Session,
        stmt,
        limit: int,
        serialize: Callable[[Any], Dict[str, Any]],
        scalars: bool,
    ) -> Dict[str, Any]:
        total = int(
            db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
            or 0
        )
        bounded = stmt.limit(limit)
        rows: Sequence[Any] = (
            list(db.scalars(bounded).all())
            if scalars
            else list(db.execute(bounded).all())
        )
        self._text_truncated = False
        items = [serialize(row) for row in rows]
        truncated = total > len(items) or self._text_truncated
        return {
            "items": items,
            "total": total,
            "returned": len(items),
            "truncated": truncated,
        }

    def _row(
        self,
        row: Any,
        fields: Sequence[str],
        json_fields: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        result = {field: self._clean(getattr(row, field)) for field in fields}
        for out_name, attr in (json_fields or {}).items():
            raw = getattr(row, attr)
            parsed: Any = raw
            if isinstance(raw, str):
                try:
                    parsed = json.loads(raw)
                except ValueError:
                    parsed = raw
            result[out_name] = self._clean(parsed)
        return result

    def _clean(self, value: Any) -> Any:
        """JSON-safe banao; lamba text kaato aur truncated flag uthao."""
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, str):
            if len(value) > EXPORT_MAX_TEXT_CHARS:
                self._text_truncated = True
                return value[:EXPORT_MAX_TEXT_CHARS]
            return value
        if isinstance(value, uuid.UUID):
            return str(value)
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, dict):
            return {str(k): self._clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._clean(item) for item in value]
        return str(value)
