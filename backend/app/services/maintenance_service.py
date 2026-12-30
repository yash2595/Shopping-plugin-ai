import hmac
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.config import get_settings
from app.repositories.maintenance_repo import MaintenanceRepository
from app.schemas.jobs import JobResult

settings = get_settings()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MaintenanceService:
    def __init__(self, maintenance_repo: Optional[MaintenanceRepository] = None):
        self.maintenance_repo = maintenance_repo or MaintenanceRepository(
            batch_size=settings.MAINTENANCE_DELETE_BATCH_SIZE,
            max_batches=settings.MAINTENANCE_MAX_DELETE_BATCHES,
        )

    def verify_secret(self, provided_secret: Optional[str]) -> bool:
        if not provided_secret or not settings.JOB_SECRET:
            return False
        # Bytes comparison: str compare_digest raises TypeError on
        # non-ASCII header values, which turned a bad secret into a 500.
        return hmac.compare_digest(
            provided_secret.encode("utf-8"), settings.JOB_SECRET.encode("utf-8")
        )

    def run_cleanup_job(self, db: Session) -> JobResult:
        """Poora retention ek transaction me: beech me fail ho to
        rollback, aadha-mita data kabhi nahi; agla worker cycle wahi
        kaam dobara imaandaari se karega (idempotent)."""
        now = utc_now()
        repo = self.maintenance_repo

        snapshot_cutoff = now - timedelta(days=settings.SNAPSHOT_RETENTION_DAYS)
        message_cutoff = now - timedelta(days=settings.MESSAGE_RETENTION_DAYS)
        notification_cutoff = now - timedelta(
            days=settings.NOTIFICATION_RETENTION_DAYS
        )
        session_cutoff = now - timedelta(
            days=settings.SESSION_INACTIVE_RETENTION_DAYS
        )
        review_summary_cutoff = now - timedelta(
            days=settings.REVIEW_SUMMARY_RETENTION_DAYS
        )
        workflow_cutoff = now - timedelta(days=settings.WORKFLOW_RETENTION_DAYS)
        pending_cutoff = now - timedelta(
            days=settings.PENDING_ACTION_RETENTION_DAYS
        )
        observation_cutoff = now - timedelta(
            days=settings.OBSERVATION_RETENTION_DAYS
        )
        email_draft_cutoff = now - timedelta(
            days=settings.EMAIL_DRAFT_RETENTION_DAYS
        )
        appointment_cutoff = now - timedelta(
            days=settings.APPOINTMENT_REQUEST_RETENTION_DAYS
        )
        attempt_cutoff = now - timedelta(
            days=settings.INTEGRATION_ATTEMPT_RETENTION_DAYS
        )
        audit_cutoff = now - timedelta(
            days=settings.INTEGRATION_AUDIT_RETENTION_DAYS
        )

        try:
            expired_tokens = repo.expire_old_auth_tokens(db, now)
            deleted_snapshots = repo.delete_snapshots_older_than(db, snapshot_cutoff)
            deleted_messages = repo.delete_messages_older_than(db, message_cutoff)
            deleted_notifications = repo.delete_notifications_older_than(
                db, notification_cutoff
            )
            deleted_sessions = repo.delete_sessions_older_than(db, session_cutoff)
            deleted_review_summaries = repo.delete_review_summaries_older_than(
                db, review_summary_cutoff
            )
            deleted_usage_counters = repo.delete_usage_older_than(
                db, (now - timedelta(days=settings.USAGE_RETENTION_DAYS)).date()
            )
            # Memory: sirf expiry beet chuki rows; consent kabhi nahi.
            deleted_expired_memories = repo.delete_expired_memories(db, now)
            # Pending: pehle TTL-beete expire (frontend report na aaya
            # ho to bhi atke nahi), phir terminal purane delete.
            expired_pending_actions = repo.expire_stale_pending_actions(db, now)
            deleted_pending_actions = repo.delete_old_pending_actions(
                db, pending_cutoff, workflow_cutoff
            )
            deleted_tool_contexts = repo.delete_old_tool_contexts(
                db, workflow_cutoff
            )
            deleted_workflow_runs = repo.delete_old_workflow_runs(
                db, workflow_cutoff
            )
            deleted_price_observations = (
                repo.delete_price_observations_older_than(db, observation_cutoff)
            )
            # Integrations: attempts pehle (apni retention), phir
            # draft/request; audit sabse aakhir me apni retention se.
            deleted_email_send_attempts = (
                repo.delete_email_send_attempts_older_than(db, attempt_cutoff)
            )
            deleted_booking_attempts = (
                repo.delete_booking_attempts_older_than(db, attempt_cutoff)
            )
            deleted_email_drafts = repo.delete_email_drafts_older_than(
                db, email_draft_cutoff
            )
            deleted_appointment_requests = (
                repo.delete_appointment_requests_older_than(
                    db, appointment_cutoff
                )
            )
            deleted_integration_audit_events = (
                repo.delete_integration_audit_older_than(db, audit_cutoff)
            )
            # Unique: adhoora form pehle apni chhoti retention se,
            # ready form lambi se; study uske baad (form FK SET NULL).
            deleted_form_saathi_sessions = (
                repo.delete_form_saathi_sessions_older_than(
                    db,
                    now
                    - timedelta(
                        days=settings.FORM_SAATHI_INCOMPLETE_RETENTION_DAYS
                    ),
                    now
                    - timedelta(
                        days=settings.FORM_SAATHI_READY_RETENTION_DAYS
                    ),
                )
            )
            deleted_study_sessions = repo.delete_study_sessions_older_than(
                db,
                now - timedelta(days=settings.STUDY_SESSION_RETENTION_DAYS),
            )
            # Calendar: pehle due notification (claim idempotent hai),
            # phir terminal purani rows ki retention. Ek hi
            # transaction: beech me fail ho to sab rollback.
            from app.services.calendar_service import CalendarService

            due = CalendarService().process_due(db, now=now, commit=False)
            # Parity schedule bhi yahin uthta hai (claim idempotent
            # hai, worker se dohra nahi chalega). Workflow banta
            # hai + notification; browser kadam frontend chalata
            # hai, dangerous kadam haan ke bina nahi.
            from app.services.parity_service import ParityService

            scheduled = ParityService().process_due_scheduled(
                db, now=now, commit=False
            )
            deleted_scheduled_tasks = (
                repo.delete_terminal_scheduled_tasks_older_than(
                    db,
                    now
                    - timedelta(
                        days=settings.SCHEDULED_TASK_RETENTION_DAYS
                    ),
                )
            )
            deleted_reminders = repo.delete_terminal_reminders_older_than(
                db, now - timedelta(days=settings.REMINDER_RETENTION_DAYS)
            )
            deleted_bills = repo.delete_paid_bills_older_than(
                db, now - timedelta(days=settings.BILL_RETENTION_DAYS)
            )
            deleted_travel_plans = repo.delete_old_travel_plans(
                db,
                now - timedelta(days=settings.TRAVEL_PLAN_RETENTION_DAYS),
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        return JobResult(
            expired_tokens=expired_tokens,
            deleted_snapshots=deleted_snapshots,
            deleted_messages=deleted_messages,
            deleted_notifications=deleted_notifications,
            deleted_sessions=deleted_sessions,
            deleted_review_summaries=deleted_review_summaries,
            deleted_usage_counters=deleted_usage_counters,
            deleted_expired_memories=deleted_expired_memories,
            expired_pending_actions=expired_pending_actions,
            deleted_pending_actions=deleted_pending_actions,
            deleted_tool_contexts=deleted_tool_contexts,
            deleted_workflow_runs=deleted_workflow_runs,
            deleted_price_observations=deleted_price_observations,
            deleted_email_drafts=deleted_email_drafts,
            deleted_email_send_attempts=deleted_email_send_attempts,
            deleted_appointment_requests=deleted_appointment_requests,
            deleted_booking_attempts=deleted_booking_attempts,
            deleted_integration_audit_events=deleted_integration_audit_events,
            deleted_form_saathi_sessions=deleted_form_saathi_sessions,
            deleted_study_sessions=deleted_study_sessions,
            reminder_notifications_created=due[
                "reminder_notifications_created"
            ],
            bill_notifications_created=due["bill_notifications_created"],
            deleted_reminders=deleted_reminders,
            deleted_bills=deleted_bills,
            deleted_travel_plans=deleted_travel_plans,
            scheduled_tasks_fired=scheduled["scheduled_tasks_fired"],
            scheduled_notifications_created=scheduled[
                "scheduled_notifications_created"
            ],
            deleted_scheduled_tasks=deleted_scheduled_tasks,
        )
