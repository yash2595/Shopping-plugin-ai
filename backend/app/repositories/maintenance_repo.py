"""Retention cleanup queries.

Har delete batch me chalta hai (id subquery + LIMIT): bada backlog ek
hi statement me poori table lock nahi karta, aur batch cap par bacha
hua hissa agle cleanup cycle me mitta hai — worker ek cycle fail ho
jaye to bhi agla cycle wahi kaam imaandaari se poora karta hai.
Counts hamesha asal rowcount ka yog hain.

Privacy consent tables yahan kabhi nahi chhoote: expired memory rows
mit ti hain, user ki consent choice nahi.
"""

from datetime import datetime, timezone

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.alert import AlertNotification
from app.models.brain import UserMemory
from app.models.product import PriceObservation, ProductSnapshot
from app.models.review import ReviewSummary
from app.models.session import Message
from app.models.session import Session as ChatSession
from app.models.usage import UsageCounter
from app.models.user import AuthToken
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
from app.models.parity import ScheduledBrowserTask

TERMINAL_WORKFLOW_STATUSES = ("done", "failed", "cancelled")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MaintenanceRepository:
    def __init__(self, batch_size: int = 1000, max_batches: int = 50):
        self.batch_size = max(1, batch_size)
        self.max_batches = max(1, max_batches)

    # -- batched primitives ---------------------------------------------
    def _delete_batched(self, db: Session, model, *conditions) -> int:
        total = 0
        for _ in range(self.max_batches):
            ids = select(model.id).where(*conditions).limit(self.batch_size)
            result = db.execute(delete(model).where(model.id.in_(ids)))
            deleted = result.rowcount or 0
            total += deleted
            if deleted < self.batch_size:
                break
        return total

    def _update_batched(self, db: Session, model, values: dict, *conditions) -> int:
        total = 0
        for _ in range(self.max_batches):
            ids = select(model.id).where(*conditions).limit(self.batch_size)
            result = db.execute(
                update(model).where(model.id.in_(ids)).values(**values)
            )
            changed = result.rowcount or 0
            total += changed
            if changed < self.batch_size:
                break
        return total

    # -- purani retention (snapshots/messages/...) -----------------------
    def delete_usage_older_than(self, db: Session, cutoff) -> int:
        return self._delete_batched(db, UsageCounter, UsageCounter.day < cutoff)

    def expire_old_auth_tokens(self, db: Session, now: datetime) -> int:
        return self._update_batched(
            db,
            AuthToken,
            {"revoked_at": now},
            AuthToken.expires_at < now,
            AuthToken.revoked_at.is_(None),
        )

    def delete_snapshots_older_than(self, db: Session, cutoff: datetime) -> int:
        return self._delete_batched(
            db, ProductSnapshot, ProductSnapshot.created_at < cutoff
        )

    def delete_messages_older_than(self, db: Session, cutoff: datetime) -> int:
        return self._delete_batched(db, Message, Message.created_at < cutoff)

    def delete_notifications_older_than(self, db: Session, cutoff: datetime) -> int:
        return self._delete_batched(
            db, AlertNotification, AlertNotification.created_at < cutoff
        )

    def delete_sessions_older_than(self, db: Session, cutoff: datetime) -> int:
        return self._delete_batched(db, ChatSession, ChatSession.updated_at < cutoff)

    def delete_review_summaries_older_than(self, db: Session, cutoff: datetime) -> int:
        return self._delete_batched(
            db, ReviewSummary, ReviewSummary.created_at < cutoff
        )

    # -- reliability retention -------------------------------------------
    def delete_expired_memories(self, db: Session, now: datetime) -> int:
        """Expiry beet chuki yaadein sab users ki mit ti hain; consent
        row aur bina-expiry preference kabhi nahi."""
        return self._delete_batched(
            db,
            UserMemory,
            UserMemory.expires_at.is_not(None),
            UserMemory.expires_at <= now,
        )

    def expire_stale_pending_actions(self, db: Session, now: datetime) -> int:
        """Frontend report kabhi na aaye to pending command hamesha ke
        liye atka nahi rehta: TTL beet te hi expired. Workflow state
        yahan nahi badalta (batch job hai); agle list/read/run par
        WorkflowService.reconcile_expired waiting_external step ko
        imaandaar failed karta hai, phir step dobara chal sakta hai."""
        return self._update_batched(
            db,
            WorkflowPendingAction,
            {
                "status": "expired",
                "detail": "Command ki samay-seema khatm ho gayi; step dobara chalao.",
                "updated_at": now,
            },
            WorkflowPendingAction.status == "pending",
            WorkflowPendingAction.expires_at < now,
        )

    def _deletable_workflow_ids(self, cutoff: datetime):
        return select(WorkflowRun.id).where(
            WorkflowRun.status.in_(TERMINAL_WORKFLOW_STATUSES),
            WorkflowRun.updated_at < cutoff,
        )

    def delete_old_pending_actions(
        self, db: Session, pending_cutoff: datetime, workflow_cutoff: datetime
    ) -> int:
        """Terminal pending commands retention ke baad, aur mitne wale
        terminal workflows ke bache commands unke saath."""
        return self._delete_batched(
            db,
            WorkflowPendingAction,
            or_(
                (
                    (WorkflowPendingAction.status != "pending")
                    & (WorkflowPendingAction.updated_at < pending_cutoff)
                ),
                WorkflowPendingAction.workflow_run_id.in_(
                    self._deletable_workflow_ids(workflow_cutoff)
                ),
            ),
        )

    def delete_old_tool_contexts(
        self, db: Session, workflow_cutoff: datetime
    ) -> int:
        """Tool context (offers/captured reviews/verdict) sirf tab mitta
        hai jab uska workflow terminal ho aur retention beet chuki ho;
        active/paused workflow ka data kabhi nahi."""
        return self._delete_batched(
            db,
            WorkflowToolContext,
            WorkflowToolContext.workflow_run_id.in_(
                self._deletable_workflow_ids(workflow_cutoff)
            ),
        )

    def delete_old_workflow_runs(self, db: Session, cutoff: datetime) -> int:
        """Sirf terminal (done/failed/cancelled) purane runs. Pending/
        running/paused/waiting_confirmation/waiting_external chahe
        kitne purane hon, retention unhe kabhi nahi mitati."""
        return self._delete_batched(
            db,
            WorkflowRun,
            WorkflowRun.status.in_(TERMINAL_WORKFLOW_STATUSES),
            WorkflowRun.updated_at < cutoff,
        )

    def delete_price_observations_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        """Knowledge/history source: dono samay (captured + server
        recorded) retention se purane hon tabhi mitta hai."""
        return self._delete_batched(
            db,
            PriceObservation,
            PriceObservation.captured_at < cutoff,
            PriceObservation.recorded_at < cutoff,
        )

    # -- integrations retention -------------------------------------------
    # Attempts/audit apni retention se, draft/request apni se. Draft
    # mitne par uske attempts FK CASCADE se saath mit te hain; audit
    # (masked, hash-only) apni retention tak rehta hai.
    def delete_email_send_attempts_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db, EmailSendAttempt, EmailSendAttempt.created_at < cutoff
        )

    def delete_booking_attempts_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db, BookingAttempt, BookingAttempt.created_at < cutoff
        )

    def delete_email_drafts_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db, EmailDraft, EmailDraft.created_at < cutoff
        )

    def delete_appointment_requests_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db, AppointmentRequest, AppointmentRequest.created_at < cutoff
        )

    def delete_integration_audit_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db, IntegrationAuditEvent, IntegrationAuditEvent.created_at < cutoff
        )

    # -- unique round retention -------------------------------------------
    def delete_form_saathi_sessions_older_than(
        self,
        db: Session,
        incomplete_cutoff: datetime,
        ready_cutoff: datetime,
    ) -> int:
        """Adhoora form (pending PII samet) incomplete retention ke
        baad, ready_to_submit apni lambi retention ke baad mitta hai.
        Taaza session kabhi nahi mitta."""
        return self._delete_batched(
            db,
            FormSaathiSession,
            or_(
                (
                    (FormSaathiSession.status != "ready_to_submit")
                    & (FormSaathiSession.updated_at < incomplete_cutoff)
                ),
                (
                    (FormSaathiSession.status == "ready_to_submit")
                    & (
                        func.coalesce(
                            FormSaathiSession.ready_at,
                            FormSaathiSession.updated_at,
                        )
                        < ready_cutoff
                    )
                ),
            ),
        )

    def delete_study_sessions_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        """Purana study record mitta hai; usse juda form session FK
        SET NULL se bacha rehta hai (apni retention se mitega)."""
        return self._delete_batched(
            db, StudySession, StudySession.updated_at < cutoff
        )


    # -- calendar retention ----------------------------------------------
    # Sirf terminal purani rows: done/cancelled reminder aur paid
    # bill. Active reminder / pending bill chahe kitna purana ho,
    # retention use kabhi nahi mitati.
    def delete_terminal_reminders_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db,
            Reminder,
            Reminder.status.in_(("done", "cancelled")),
            Reminder.updated_at < cutoff,
        )

    def delete_paid_bills_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db,
            Bill,
            Bill.status == "paid",
            Bill.updated_at < cutoff,
        )

    # -- travel retention -----------------------------------------------
    # Cancel hua plan purana ho, ya yatra ki tareekh cutoff se pehle
    # beet chuki ho — tabhi mitta hai. Aane wali yatra ka plan
    # chahe kitna purana bana ho, retention use kabhi nahi mitati.
    # Plan mitne se uska reminder/bill nahi mitta (woh user ke
    # apne record hain, apni retention se mitenge).
    def delete_old_travel_plans(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db,
            TravelPlan,
            or_(
                (TravelPlan.status == "cancelled")
                & (TravelPlan.updated_at < cutoff),
                TravelPlan.travel_date < cutoff.date(),
            ),
        )

    # -- parity retention -------------------------------------------------
    # Sirf terminal (done/cancelled) purane schedule mitte hain;
    # active/paused schedule kabhi retention se nahi mitta.
    # Shortcut aur site rule user ki setting hain — retention nahi.
    def delete_terminal_scheduled_tasks_older_than(
        self, db: Session, cutoff: datetime
    ) -> int:
        return self._delete_batched(
            db,
            ScheduledBrowserTask,
            ScheduledBrowserTask.status.in_(("done", "cancelled")),
            ScheduledBrowserTask.updated_at < cutoff,
        )
