"""Parity API: saved shortcut, scheduled browser task, per-site
permission. Sab owner-scoped (dusre ka 404), delete/cancel par
confirmation gate, dangerous kadam dobara chalane par bhi gate."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_ai_provider, get_current_user, get_parity_service
from app.ai.contracts import AIProvider
from app.models.user import User
from app.schemas.parity import (
    ConfirmBody,
    DeletedRead,
    ScheduledTaskCreate,
    ScheduledTaskList,
    ScheduledTaskRead,
    ScheduledTaskUpdate,
    ShortcutCreate,
    ShortcutList,
    ShortcutRead,
    ShortcutRunByPhrase,
    ShortcutRunRead,
    ShortcutUpdate,
    SiteCheckRead,
    SiteCheckRequest,
    SitePermissionList,
    SitePermissionRead,
    SitePermissionSet,
)
from app.services.parity_service import ParityError, ParityService

shortcuts_router = APIRouter(prefix="/v1/shortcuts", tags=["shortcuts"])
scheduled_router = APIRouter(
    prefix="/v1/scheduled-tasks", tags=["scheduled-tasks"]
)
site_router = APIRouter(
    prefix="/v1/site-permissions", tags=["site-permissions"]
)


def _raise(err: ParityError):
    raise HTTPException(
        status_code=err.status_code,
        detail={"code": err.code, "message": err.message},
    )


def _steps(row):
    return json.loads(row.steps_json) if row.steps_json else None


def _shortcut_read(row) -> ShortcutRead:
    return ShortcutRead(
        id=row.id,
        name=row.name,
        trigger_phrase=row.trigger_phrase,
        goal=row.goal,
        skill=row.skill,
        intent=row.intent,
        dangerous_action=row.dangerous_action,
        steps=_steps(row),
        has_dangerous_step=row.has_dangerous_step,
        source_workflow_run_id=row.source_workflow_run_id,
        run_count=row.run_count,
        last_run_at=row.last_run_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _scheduled_read(row) -> ScheduledTaskRead:
    return ScheduledTaskRead(
        id=row.id,
        title=row.title,
        goal=row.goal,
        skill=row.skill,
        intent=row.intent,
        dangerous_action=row.dangerous_action,
        steps=_steps(row),
        has_dangerous_step=row.has_dangerous_step,
        shortcut_id=row.shortcut_id,
        recurrence=row.recurrence,
        run_at=row.run_at,
        next_run_at=row.next_run_at,
        timezone_name=row.timezone_name,
        status=row.status,
        last_run_at=row.last_run_at,
        last_workflow_run_id=row.last_workflow_run_id,
        last_result=row.last_result,
        run_count=row.run_count,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _site_read(row) -> SitePermissionRead:
    from shopping_ai.browser_agent_policy import is_financial_host

    return SitePermissionRead(
        id=row.id,
        host=row.host,
        permission=row.permission,
        note=row.note,
        financial=is_financial_host(row.host),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# -- saved shortcuts -------------------------------------------------------


@shortcuts_router.post("", response_model=ShortcutRead, status_code=201)
def create_shortcut(
    data: ShortcutCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    """Apna workflow/bol save karo ("mera subah wala kaam")."""
    try:
        return _shortcut_read(service.create_shortcut(db, current_user, data))
    except ParityError as err:
        _raise(err)


@shortcuts_router.get("", response_model=ShortcutList)
def list_shortcuts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    return {
        "shortcuts": [
            _shortcut_read(row)
            for row in service.list_shortcuts(db, current_user)
        ]
    }


@shortcuts_router.post("/run-by-phrase", response_model=ShortcutRunRead)
async def run_shortcut_by_phrase(
    data: ShortcutRunByPhrase,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
):
    """Ek bol par shortcut chalao. Emergency bol pehle hai;
    dangerous kadam confirmation gate par rukega."""
    try:
        shortcut = service.resolve_phrase(db, current_user, data.phrase)
        return await service.run_shortcut(
            db,
            current_user,
            shortcut,
            heard=data.phrase,
            ai_provider=ai_provider,
        )
    except ParityError as err:
        _raise(err)


@shortcuts_router.get("/{id}", response_model=ShortcutRead)
def get_shortcut(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    try:
        return _shortcut_read(service.get_shortcut(db, current_user, id))
    except ParityError as err:
        _raise(err)


@shortcuts_router.patch("/{id}", response_model=ShortcutRead)
def update_shortcut(
    id: uuid.UUID,
    data: ShortcutUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    try:
        return _shortcut_read(
            service.update_shortcut(db, current_user, id, data)
        )
    except ParityError as err:
        _raise(err)


@shortcuts_router.post("/{id}/run", response_model=ShortcutRunRead)
async def run_shortcut(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
):
    """Shortcut dobara chalao: naya workflow, dangerous gate phir se."""
    try:
        shortcut = service.get_shortcut(db, current_user, id)
        return await service.run_shortcut(
            db,
            current_user,
            shortcut,
            heard=shortcut.trigger_phrase,
            ai_provider=ai_provider,
        )
    except ParityError as err:
        _raise(err)


@shortcuts_router.post("/{id}/delete", response_model=DeletedRead)
def delete_shortcut(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    try:
        deleted_id = service.delete_shortcut(
            db, current_user, id, confirmed=data.confirmed
        )
    except ParityError as err:
        _raise(err)
    return {"deleted": True, "id": deleted_id}


# -- scheduled browser tasks ------------------------------------------------


@scheduled_router.post("", response_model=ScheduledTaskRead, status_code=201)
def create_scheduled_task(
    data: ScheduledTaskCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    """Browser kaam samay par schedule karo (ek baar/roz/hafte,
    Asia/Kolkata ghadi)."""
    try:
        return _scheduled_read(
            service.create_scheduled_task(db, current_user, data)
        )
    except ParityError as err:
        _raise(err)


@scheduled_router.get("", response_model=ScheduledTaskList)
def list_scheduled_tasks(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    return {
        "scheduled_tasks": [
            _scheduled_read(row)
            for row in service.list_scheduled_tasks(db, current_user)
        ]
    }


@scheduled_router.get("/{id}", response_model=ScheduledTaskRead)
def get_scheduled_task(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    try:
        return _scheduled_read(
            service.get_scheduled_task(db, current_user, id)
        )
    except ParityError as err:
        _raise(err)


@scheduled_router.patch("/{id}", response_model=ScheduledTaskRead)
def update_scheduled_task(
    id: uuid.UUID,
    data: ScheduledTaskUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    """Samay/recurrence badlo, pause karo (status=paused) ya
    phir chalu karo (status=active)."""
    try:
        return _scheduled_read(
            service.update_scheduled_task(db, current_user, id, data)
        )
    except ParityError as err:
        _raise(err)


@scheduled_router.post("/{id}/cancel", response_model=ScheduledTaskRead)
def cancel_scheduled_task(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    """Schedule band karo — sirf confirmed=true par."""
    try:
        return _scheduled_read(
            service.cancel_scheduled_task(
                db, current_user, id, confirmed=data.confirmed
            )
        )
    except ParityError as err:
        _raise(err)


@scheduled_router.post("/{id}/delete", response_model=DeletedRead)
def delete_scheduled_task(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    try:
        deleted_id = service.delete_scheduled_task(
            db, current_user, id, confirmed=data.confirmed
        )
    except ParityError as err:
        _raise(err)
    return {"deleted": True, "id": deleted_id}


# -- per-site permissions ----------------------------------------------------


@site_router.get("", response_model=SitePermissionList)
def list_site_permissions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    return {
        "site_permissions": [
            _site_read(row)
            for row in service.list_site_rules(db, current_user)
        ]
    }


@site_router.put("", response_model=SitePermissionRead)
def set_site_permission(
    data: SitePermissionSet,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    """Ek site ki setting rakho/badlo: allow, block ya confirm.
    Financial site par allow ke baad bhi extra confirm lagega."""
    try:
        return _site_read(service.set_site_rule(db, current_user, data))
    except ParityError as err:
        _raise(err)


@site_router.post("/check", response_model=SiteCheckRead)
def check_site_permission(
    data: SiteCheckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    """Is site par ye kaam chalega? Policy module ka faisla,
    wajah ke saath (white-box)."""
    return service.check_site(
        db,
        current_user,
        url=data.url,
        action=data.action,
        category=data.category,
    )


@site_router.post("/{id}/delete", response_model=DeletedRead)
def delete_site_permission(
    id: uuid.UUID,
    data: ConfirmBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ParityService = Depends(get_parity_service),
):
    try:
        deleted_id = service.delete_site_rule(
            db, current_user, id, confirmed=data.confirmed
        )
    except ParityError as err:
        _raise(err)
    return {"deleted": True, "id": deleted_id}
