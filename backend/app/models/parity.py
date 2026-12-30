"""Competitor-parity tables: saved shortcut, scheduled browser task,
per-site permission rule.

Teeno owner-scoped hain (user_id FK, CASCADE): dusre user ki row
kabhi milti hi nahi, upar ki parat imaandaari se 404 deti hai.

Shortcut/scheduled task ka asal kaam (goal/skill/intent/steps)
yahan definition ke roop me rehta hai; chalane par har baar naya
WorkflowRun banta hai — purana run dobara nahi chalta, aur
dangerous step ki confirmation har naye run par phir lagti hai
(confirmed kabhi save nahi hota).

Scheduled task ka samay Asia/Kolkata ki ghadi se samjha jata hai,
store UTC-aware hota hai. ``last_claimed_for`` woh due pal hai jo
worker claim kar chuka — wahi pal dobara kabhi nahi chalega.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

SHORTCUT_SKILLS = (
    "shopping", "email", "doctor", "reminder", "bill", "travel",
    "emergency", "general", "social",
)
DANGEROUS_ACTIONS = (
    "add_to_cart", "purchase", "send_email", "book_appointment",
    "delete", "create_reminder", "create_bill", "mark_bill_paid",
    "create_travel_plan",
)
SCHEDULE_RECURRENCES = ("none", "daily", "weekly")
SCHEDULE_STATUSES = ("active", "paused", "done", "cancelled")
SITE_PERMISSIONS = ("allow", "block", "confirm")
SCHEDULE_TIMEZONE = "Asia/Kolkata"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SavedShortcut(Base):
    """User ka save kiya workflow/bol: "mera subah wala kaam"."""

    __tablename__ = "saved_shortcuts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Bolne wala vaakya jaisa user ne diya; normalized roop match
    # ke liye hai (case/space/punctuation ka farq nahi padta).
    trigger_phrase: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_trigger: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    goal: Mapped[str] = mapped_column(String(500), nullable=False)
    skill: Mapped[str] = mapped_column(String(30), nullable=False)
    intent: Mapped[str] = mapped_column(String(60), nullable=False)
    dangerous_action: Mapped[Optional[str]] = mapped_column(
        String(40), nullable=True
    )
    # Custom steps ka JSON (WorkflowStepCreate roop) ya null jab
    # planner skill/intent se plan banayega. Confirmed/status yahan
    # kabhi store nahi hota.
    steps_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    has_dangerous_step: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    source_workflow_run_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    run_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    last_run_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "skill IN ('shopping','email','doctor','reminder','bill',"
            "'travel','emergency','general','social')",
            name="ck_saved_shortcuts_skill",
        ),
        CheckConstraint(
            "dangerous_action IS NULL OR dangerous_action IN "
            "('add_to_cart','purchase','send_email','book_appointment',"
            "'delete','create_reminder','create_bill','mark_bill_paid',"
            "'create_travel_plan')",
            name="ck_saved_shortcuts_dangerous",
        ),
        CheckConstraint(
            "run_count >= 0", name="ck_saved_shortcuts_run_count"
        ),
        Index(
            "uq_saved_shortcuts_user_trigger",
            "user_id",
            "normalized_trigger",
            unique=True,
        ),
        Index("ix_saved_shortcuts_user_created", "user_id", "created_at"),
    )

    user = relationship("User")


class ScheduledBrowserTask(Base):
    """Samay par chalne wala browser kaam (ek baar / roz / hafte)."""

    __tablename__ = "scheduled_browser_tasks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    goal: Mapped[str] = mapped_column(String(500), nullable=False)
    skill: Mapped[str] = mapped_column(String(30), nullable=False)
    intent: Mapped[str] = mapped_column(String(60), nullable=False)
    dangerous_action: Mapped[Optional[str]] = mapped_column(
        String(40), nullable=True
    )
    steps_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    has_dangerous_step: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # Shortcut se bana ho to uska sandarbh; shortcut mite to schedule
    # apni definition se chalta rehta hai (SET NULL).
    shortcut_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("saved_shortcuts.id", ondelete="SET NULL"),
        nullable=True,
    )
    recurrence: Mapped[str] = mapped_column(
        String(20), default="none", nullable=False
    )
    # Pehla pal jaisa user ne diya (UTC-aware store) aur agla pal
    # jab worker uthayega (sirf active par). Ghadi Asia/Kolkata ki.
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    next_run_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    timezone_name: Mapped[str] = mapped_column(
        String(40), default=SCHEDULE_TIMEZONE, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), default="active", nullable=False
    )
    last_claimed_for: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_run_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_workflow_run_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Aakhri baar ka imaandaar natija: workflow status ya
    # 'blocked_site' / 'waiting_confirmation' jaisa saaf shabd.
    last_result: Mapped[Optional[str]] = mapped_column(
        String(60), nullable=True
    )
    run_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "skill IN ('shopping','email','doctor','reminder','bill',"
            "'travel','emergency','general','social')",
            name="ck_scheduled_tasks_skill",
        ),
        CheckConstraint(
            "dangerous_action IS NULL OR dangerous_action IN "
            "('add_to_cart','purchase','send_email','book_appointment',"
            "'delete','create_reminder','create_bill','mark_bill_paid',"
            "'create_travel_plan')",
            name="ck_scheduled_tasks_dangerous",
        ),
        CheckConstraint(
            "recurrence IN ('none','daily','weekly')",
            name="ck_scheduled_tasks_recurrence",
        ),
        CheckConstraint(
            "status IN ('active','paused','done','cancelled')",
            name="ck_scheduled_tasks_status",
        ),
        CheckConstraint(
            "status <> 'active' OR next_run_at IS NOT NULL",
            name="ck_scheduled_tasks_active_next",
        ),
        CheckConstraint(
            "timezone_name = 'Asia/Kolkata'",
            name="ck_scheduled_tasks_timezone",
        ),
        CheckConstraint(
            "run_count >= 0", name="ck_scheduled_tasks_run_count"
        ),
        Index(
            "ix_scheduled_tasks_user_status_next",
            "user_id",
            "status",
            "next_run_at",
        ),
        Index("ix_scheduled_tasks_due", "status", "next_run_at"),
    )

    user = relationship("User")


class SitePermissionRule(Base):
    """Ek host par user ki setting: allow / block / confirm."""

    __tablename__ = "site_permission_rules"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # Normalize kiya host (lowercase, bina scheme/path).
    host: Mapped[str] = mapped_column(String(253), nullable=False)
    permission: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "permission IN ('allow','block','confirm')",
            name="ck_site_permission_rules_permission",
        ),
        Index(
            "uq_site_permission_rules_user_host",
            "user_id",
            "host",
            unique=True,
        ),
        Index("ix_site_permission_rules_user", "user_id", "permission"),
    )

    user = relationship("User")
