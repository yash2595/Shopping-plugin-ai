"""Workflow API schemas. Response me har step ka white-box record hai
(suna/samjha/kar raha/ho gaya/nahi ho paya) taaki frontend seedha dikha sake."""

import uuid
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.tool_flow import PendingActionRead, ToolContextRead

Skill = Literal[
    "shopping", "email", "doctor", "reminder", "bill", "travel",
    "emergency", "general", "social",
]
DangerousAction = Literal[
    "add_to_cart", "purchase", "send_email", "book_appointment", "delete",
    "create_reminder", "create_bill", "mark_bill_paid", "create_travel_plan",
]
WorkflowStatus = Literal[
    "pending",
    "running",
    "waiting_confirmation",
    "waiting_external",
    "paused",
    "done",
    "failed",
    "cancelled",
]
StepStatus = Literal[
    "pending",
    "running",
    "waiting_confirmation",
    "waiting_external",
    "done",
    "failed",
    "cancelled",
]


class WorkflowStepCreate(BaseModel):
    step_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,100}$")
    title: str = Field(min_length=1, max_length=500)
    kind: str = Field(min_length=1, max_length=60)
    tool: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,100}$")
    verification: str = Field(min_length=1, max_length=500)
    depends_on: List[str] = Field(default_factory=list, max_length=29)
    dangerous_action: Optional[DangerousAction] = None
    requires_confirmation: bool = False
    max_retries: int = Field(default=2, ge=0, le=5)
    timeout_seconds: float = Field(default=30.0, gt=0, le=300)


class WorkflowCreate(BaseModel):
    """Brain route se workflow: skill/intent do, planner steps banayega.
    Ya apne steps do (depends_on ke saath) — dono ek saath nahi."""

    goal: str = Field(min_length=1, max_length=500)
    skill: Skill
    intent: str = Field(min_length=1, max_length=60)
    dangerous_action: Optional[DangerousAction] = None
    understood: Optional[str] = Field(default=None, max_length=500)
    clarification_question: Optional[str] = Field(default=None, max_length=500)
    steps: Optional[List[WorkflowStepCreate]] = Field(
        default=None, min_length=1, max_length=30
    )


class ConfirmRequest(BaseModel):
    step_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,100}$")
    approved: bool


class WhiteBoxRead(BaseModel):
    heard: str
    understood: str
    doing: str
    done: Optional[str] = None
    failed: Optional[str] = None


class StepRead(BaseModel):
    step_id: str
    title: str
    kind: str
    tool: str
    verification: str
    depends_on: List[str]
    dangerous_action: Optional[str] = None
    requires_confirmation: bool
    confirmed: bool
    status: StepStatus
    attempts: int
    max_retries: int
    timeout_seconds: float
    detail: Optional[str] = None
    error_code: Optional[str] = None


class RecordRead(BaseModel):
    seq: int
    step_id: str
    status: StepStatus
    attempt: int
    white_box: WhiteBoxRead


class WorkflowRead(BaseModel):
    id: uuid.UUID
    workflow_key: str
    skill: str
    intent: str
    goal: str
    status: WorkflowStatus
    pause_code: Optional[str] = None
    version: int
    heard: str
    understood: str
    steps: List[StepRead]
    records: List[RecordRead]
    # Hissa C: frontend executor ke pending browser-action commands aur
    # tool data (offers/verdict). List view me khaali rehte hain.
    pending_actions: List[PendingActionRead] = Field(default_factory=list)
    tool_context: Optional[ToolContextRead] = None
    created_at: datetime
    updated_at: datetime


class WorkflowMetricsRead(BaseModel):
    total: int
    by_status: dict
    done: int
    failed: int
    cancelled: int
    active: int
    stuck_by_reason: dict
    steps_by_status: dict
    # steps_by_status kitne (sabse naye, max 500) workflows ke sample
    # par bana — total poora hai, steps sample imaandaar labelled hai.
    steps_sampled_workflows: int = 0
    success_rate: Optional[float] = None
