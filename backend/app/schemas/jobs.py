from app.schemas.common import BaseSchema


class JobResult(BaseSchema):
    """Cleanup job ke imaandaar counts: har number asal me hue
    expire/delete ka hai, andaza kabhi nahi. Batch cap par bacha
    backlog agle cycle me mitega, count me chhupa nahi rahega."""

    expired_tokens: int
    deleted_snapshots: int
    deleted_messages: int
    deleted_notifications: int
    deleted_sessions: int = 0
    deleted_review_summaries: int = 0
    deleted_usage_counters: int = 0
    # Reliability retention (memory/workflow/pending/tool/knowledge).
    deleted_expired_memories: int = 0
    expired_pending_actions: int = 0
    deleted_pending_actions: int = 0
    deleted_tool_contexts: int = 0
    deleted_workflow_runs: int = 0
    deleted_price_observations: int = 0
    # Integrations retention (draft/request/attempts/audit).
    deleted_email_drafts: int = 0
    deleted_email_send_attempts: int = 0
    deleted_appointment_requests: int = 0
    deleted_booking_attempts: int = 0
    deleted_integration_audit_events: int = 0
    # Unique round retention (form PII samet / study record).
    deleted_form_saathi_sessions: int = 0
    deleted_study_sessions: int = 0
    # Calendar: due notification bane + terminal purani rows mite.
    reminder_notifications_created: int = 0
    bill_notifications_created: int = 0
    deleted_reminders: int = 0
    deleted_bills: int = 0
    # Travel: cancel hue purane / yatra beetne ke baad purane plans.
    deleted_travel_plans: int = 0
    # Parity: samay par chale schedule + terminal purane schedule mite.
    scheduled_tasks_fired: int = 0
    scheduled_notifications_created: int = 0
    deleted_scheduled_tasks: int = 0
