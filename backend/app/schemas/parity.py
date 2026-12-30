"""Parity API contract: shortcut, scheduled task, site permission.

Samay hamesha timezone-aware ISO hai; schedule ki ghadi
Asia/Kolkata hai (``timezone_name`` sirf wahi chalega, server
andaza nahi lagata). Delete/cancel par ``confirmed`` sirf asal
JSON ``true`` chalega (StrictBool).
"""

import uuid
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import Field, StrictBool, field_validator, model_validator

from app.schemas.common import BaseSchema
from app.schemas.workflow import DangerousAction, Skill, WorkflowStepCreate

ScheduleRecurrence = Literal["none", "daily", "weekly"]
ScheduleStatus = Literal["active", "paused", "done", "cancelled"]
SitePermission = Literal["allow", "block", "confirm"]


def _clean_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("khaali nahi ho sakta")
    return cleaned


def _clean_note(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and (
        value.tzinfo is None or value.utcoffset() is None
    ):
        raise ValueError("samay timezone-aware ISO hona chahiye")
    return value


class ConfirmBody(BaseSchema):
    """Khatarnak kadam ka gate: confirmed asal true ho tabhi aage."""

    confirmed: StrictBool = False


class DeletedRead(BaseSchema):
    deleted: bool = True
    id: uuid.UUID


# -- saved shortcut -------------------------------------------------------


class ShortcutCreate(BaseSchema):
    """Ya to pura kaam do (goal/skill/intent, chaaho to steps), ya
    ``from_workflow_id`` do — us run ki definition copy hogi,
    confirmed/status kabhi copy nahi hota."""

    name: str = Field(min_length=1, max_length=120)
    trigger_phrase: str = Field(min_length=1, max_length=200)
    goal: Optional[str] = Field(default=None, min_length=1, max_length=500)
    skill: Optional[Skill] = None
    intent: Optional[str] = Field(default=None, min_length=1, max_length=60)
    dangerous_action: Optional[DangerousAction] = None
    steps: Optional[List[WorkflowStepCreate]] = Field(
        default=None, min_length=1, max_length=30
    )
    from_workflow_id: Optional[uuid.UUID] = None

    _name = field_validator("name")(classmethod(lambda cls, v: _clean_text(v)))
    _trigger = field_validator("trigger_phrase")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _goal = field_validator("goal")(classmethod(lambda cls, v: _clean_text(v)))
    _intent = field_validator("intent")(
        classmethod(lambda cls, v: _clean_text(v))
    )

    @model_validator(mode="after")
    def _definition_present(self):
        if self.from_workflow_id is None and (
            self.goal is None or self.skill is None or self.intent is None
        ):
            raise ValueError(
                "goal, skill aur intent do, ya from_workflow_id do"
            )
        return self


class ShortcutUpdate(BaseSchema):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    trigger_phrase: Optional[str] = Field(
        default=None, min_length=1, max_length=200
    )
    goal: Optional[str] = Field(default=None, min_length=1, max_length=500)
    skill: Optional[Skill] = None
    intent: Optional[str] = Field(default=None, min_length=1, max_length=60)
    dangerous_action: Optional[DangerousAction] = None
    steps: Optional[List[WorkflowStepCreate]] = Field(
        default=None, min_length=1, max_length=30
    )
    # Steps hatakar planner par wapas jaana ho to asal true bhejo.
    clear_steps: StrictBool = False

    _name = field_validator("name")(classmethod(lambda cls, v: _clean_text(v)))
    _trigger = field_validator("trigger_phrase")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _goal = field_validator("goal")(classmethod(lambda cls, v: _clean_text(v)))
    _intent = field_validator("intent")(
        classmethod(lambda cls, v: _clean_text(v))
    )


class ShortcutRead(BaseSchema):
    id: uuid.UUID
    name: str
    trigger_phrase: str
    goal: str
    skill: Skill
    intent: str
    dangerous_action: Optional[str] = None
    steps: Optional[List[WorkflowStepCreate]] = None
    has_dangerous_step: bool
    source_workflow_run_id: Optional[uuid.UUID] = None
    run_count: int
    last_run_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class ShortcutList(BaseSchema):
    shortcuts: List[ShortcutRead]


class ShortcutRunByPhrase(BaseSchema):
    """Ek bol: "mera subah wala kaam chalao"."""

    phrase: str = Field(min_length=1, max_length=500)

    _phrase = field_validator("phrase")(
        classmethod(lambda cls, v: _clean_text(v))
    )


class ShortcutRunRead(BaseSchema):
    """Chalane ka white-box natija: naya workflow bana, haalat ye hai.
    Dangerous step ho to workflow waiting_confirmation par rukega —
    haan workflow ke confirm raaste se hi milegi."""

    shortcut_id: uuid.UUID
    shortcut_name: str
    workflow_id: uuid.UUID
    workflow_status: str
    needs_confirmation: bool
    message: str


# -- scheduled browser task ------------------------------------------------


class ScheduledTaskCreate(BaseSchema):
    """Kaam ya to seedha do, ya ``shortcut_id`` do (definition wahi
    se copy hogi). ``run_at`` bhavishya ka timezone-aware pal hai;
    recurrence ki ghadi Asia/Kolkata hai."""

    title: str = Field(min_length=1, max_length=200)
    run_at: datetime
    recurrence: ScheduleRecurrence = "none"
    timezone_name: Literal["Asia/Kolkata"] = "Asia/Kolkata"
    shortcut_id: Optional[uuid.UUID] = None
    goal: Optional[str] = Field(default=None, min_length=1, max_length=500)
    skill: Optional[Skill] = None
    intent: Optional[str] = Field(default=None, min_length=1, max_length=60)
    dangerous_action: Optional[DangerousAction] = None
    steps: Optional[List[WorkflowStepCreate]] = Field(
        default=None, min_length=1, max_length=30
    )

    _title = field_validator("title")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _goal = field_validator("goal")(classmethod(lambda cls, v: _clean_text(v)))
    _intent = field_validator("intent")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _run_at = field_validator("run_at")(
        classmethod(lambda cls, v: _aware(v))
    )

    @model_validator(mode="after")
    def _definition_present(self):
        if self.shortcut_id is None and (
            self.goal is None or self.skill is None or self.intent is None
        ):
            raise ValueError("goal, skill aur intent do, ya shortcut_id do")
        return self


class ScheduledTaskUpdate(BaseSchema):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    run_at: Optional[datetime] = None
    recurrence: Optional[ScheduleRecurrence] = None
    # Sirf active/paused yahan se; done/cancelled worker/cancel se.
    status: Optional[Literal["active", "paused"]] = None

    _title = field_validator("title")(
        classmethod(lambda cls, v: _clean_text(v))
    )
    _run_at = field_validator("run_at")(
        classmethod(lambda cls, v: _aware(v))
    )


class ScheduledTaskRead(BaseSchema):
    id: uuid.UUID
    title: str
    goal: str
    skill: Skill
    intent: str
    dangerous_action: Optional[str] = None
    steps: Optional[List[WorkflowStepCreate]] = None
    has_dangerous_step: bool
    shortcut_id: Optional[uuid.UUID] = None
    recurrence: ScheduleRecurrence
    run_at: datetime
    next_run_at: Optional[datetime] = None
    timezone_name: str
    status: ScheduleStatus
    last_run_at: Optional[datetime] = None
    last_workflow_run_id: Optional[uuid.UUID] = None
    last_result: Optional[str] = None
    run_count: int
    created_at: datetime
    updated_at: datetime


class ScheduledTaskList(BaseSchema):
    scheduled_tasks: List[ScheduledTaskRead]


# -- per-site permission ----------------------------------------------------


class SitePermissionSet(BaseSchema):
    """Host ya pura URL do; server normalize karke host rakhega."""

    host: str = Field(min_length=1, max_length=500)
    permission: SitePermission
    note: Optional[str] = Field(default=None, max_length=500)

    _host = field_validator("host")(classmethod(lambda cls, v: _clean_text(v)))
    _note = field_validator("note")(classmethod(lambda cls, v: _clean_note(v)))


class SitePermissionRead(BaseSchema):
    id: uuid.UUID
    host: str
    permission: SitePermission
    note: Optional[str] = None
    financial: bool
    created_at: datetime
    updated_at: datetime


class SitePermissionList(BaseSchema):
    site_permissions: List[SitePermissionRead]


class SiteCheckRequest(BaseSchema):
    url: str = Field(min_length=1, max_length=2000)
    action: str = Field(default="read", min_length=1, max_length=60)
    category: Optional[str] = Field(default=None, max_length=60)

    _url = field_validator("url")(classmethod(lambda cls, v: _clean_text(v)))


class SiteCheckRead(BaseSchema):
    host: str
    allowed: bool
    needs_confirmation: bool
    financial: bool
    # User ki lagi setting (allow/block/confirm) ya null.
    permission: Optional[SitePermission] = None
    reason: str
