"""Orchestration workflow state: owner-scoped persisted checkpoint.

Poori WorkflowState (steps/records/version) state_json me rehti hai taaki
restart ke baad wahin se resume ho; status/skill/version alag columns me
metrics aur CAS ke liye. Har row sirf apne user ki hai (user_id FK)."""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


WORKFLOW_STATUSES = (
    "pending",
    "running",
    "waiting_confirmation",
    "waiting_external",
    "paused",
    "done",
    "failed",
    "cancelled",
)


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # Engine ka workflow_id (hex) — checkpoint binding ke liye.
    workflow_key: Mapped[str] = mapped_column(String(64), nullable=False)
    skill: Mapped[str] = mapped_column(String(30), nullable=False)
    intent: Mapped[str] = mapped_column(String(60), nullable=False)
    goal: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    pause_code: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    state_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','running','waiting_confirmation',"
            "'waiting_external','paused','done','failed','cancelled')",
            name="ck_workflow_runs_status",
        ),
        CheckConstraint("version >= 0", name="ck_workflow_runs_version"),
        Index("ix_workflow_runs_user_status", "user_id", "status"),
        Index("ix_workflow_runs_user_created", "user_id", "created_at"),
        Index("ix_workflow_runs_status_updated", "status", "updated_at"),
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821


# ---- Tool flow state (Hissa C) -------------------------------------------
# WorkflowState (ai/) me data/context field nahi hai, isliye tool handlers
# ka asal data (offers, captured reviews, verdict) aur frontend executor ke
# pending browser-action commands backend ki apni owner-scoped tables me
# rehte hain. Browser-action step command bante hi done NAHI hota:
# wo waiting_external rehta hai aur frontend ke asal report par hi
# done/failed hota hai — nakli success kabhi nahi.

PENDING_ACTION_STATUSES = ("pending", "reported", "failed", "expired", "cancelled")
PENDING_ACTION_TOOLS = (
    "open_offer",
    "scroll_to_reviews",
    "capture_reviews",
    "doctor_search",
)


class WorkflowToolContext(Base):
    """Ek workflow ka tool data: search offers, chuna offer, captured
    reviews, comparison, verdict. Ek workflow = ek row (upsert)."""

    __tablename__ = "workflow_tool_contexts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # Bounded JSON (service layer size cap lagati hai): query, budget_inr,
    # use_case, offers[], selected_offer, captured_reviews[] (sirf
    # rating/title/text — author/PII nahi), comparison, verdict,
    # doctor_search. Raw review text yahan workflow ke jeevan bhar rehta
    # hai taaki analyze step checkpoint/resume par dobara chal sake;
    # workflow delete/erasure par CASCADE se saaf.
    context_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        Index("ix_workflow_tool_contexts_user", "user_id"),
    )


class WorkflowPendingAction(Base):
    """Frontend executor ke liye browser-action command (open/scroll/
    capture). Backend khud browser nahi chalata: command pending rehta
    hai, frontend asal result report karta hai, tabhi aage ka step
    (jaise analyze_reviews) us data par chalta hai."""

    __tablename__ = "workflow_pending_actions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    step_id: Mapped[str] = mapped_column(String(100), nullable=False)
    tool: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    # Command payload (offer url/index, scroll target, capture limit).
    command_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # Frontend ka report kiya result (bounded, validated) ya fail wajah.
    result_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    detail: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    reported_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','reported','failed','expired','cancelled')",
            name="ck_workflow_pending_actions_status",
        ),
        CheckConstraint(
            "tool IN ('open_offer','scroll_to_reviews','capture_reviews','doctor_search')",
            name="ck_workflow_pending_actions_tool",
        ),
        Index(
            "ix_workflow_pending_actions_run_status",
            "workflow_run_id",
            "status",
        ),
        Index("ix_workflow_pending_actions_user", "user_id"),
        Index(
            "uq_workflow_pending_actions_run_step_pending",
            "workflow_run_id",
            "step_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_workflow_pending_actions_status_expires",
            "status",
            "expires_at",
        ),
    )
