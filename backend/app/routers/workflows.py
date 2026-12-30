"""Orchestration workflow API: banana, chalana, pause/resume/cancel,
khatarnak step par haan/na, tool context (search offers state),
frontend pending-action commands aur unke asal result ki report, aur
apni health/metrics. Sab owner-scoped: dusre user ka workflow har
raaste par 404 hai."""

import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.ai.contracts import AIProvider
from app.deps import get_ai_provider, get_current_user, get_workflow_service
from app.models.user import User
from app.schemas.workflow import (
    ConfirmRequest,
    RecordRead,
    StepRead,
    WhiteBoxRead,
    WorkflowCreate,
    WorkflowMetricsRead,
    WorkflowRead,
)
from app.schemas.tool_flow import (
    PendingActionRead,
    PendingActionReport,
    ToolContextPut,
    ToolContextRead,
)
from app.services.workflow_service import WorkflowService

router = APIRouter(prefix="/v1/workflows", tags=["workflows"])


def _read(service: WorkflowService, user: User, run, db=None) -> WorkflowRead:
    # Pehle pending commands ki expiry reconcile karo (waiting_external
    # step imaandaar failed ho), phir state padho — warna response me
    # purana waiting step aur naya version aapas me jhooth bolenge.
    pending_rows = (
        service.list_pending_actions(db, user, run, only_pending=True)
        if db is not None
        else []
    )
    if db is not None:
        db.refresh(run)
    state = service.load_state(user, run)
    return WorkflowRead(
        id=run.id,
        workflow_key=run.workflow_key,
        skill=run.skill,
        intent=run.intent,
        goal=run.goal,
        status=run.status,
        pause_code=run.pause_code,
        version=run.version,
        heard=state.heard,
        understood=state.understood,
        steps=[
            StepRead(
                step_id=s.step_id,
                title=s.title,
                kind=s.kind,
                tool=s.tool,
                verification=s.verification,
                depends_on=list(s.depends_on),
                dangerous_action=s.dangerous_action,
                requires_confirmation=s.requires_confirmation,
                confirmed=s.confirmed,
                status=s.status,
                attempts=s.attempts,
                max_retries=s.max_retries,
                timeout_seconds=s.timeout_seconds,
                detail=s.detail,
                error_code=s.error_code,
            )
            for s in state.steps
        ],
        records=[
            RecordRead(
                seq=r.seq,
                step_id=r.step_id,
                status=r.status,
                attempt=r.attempt,
                white_box=WhiteBoxRead(
                    heard=r.white_box.heard,
                    understood=r.white_box.understood,
                    doing=r.white_box.doing,
                    done=r.white_box.done,
                    failed=r.white_box.failed,
                ),
            )
            for r in state.records
        ],
        pending_actions=[service.pending_read(row) for row in pending_rows],
        tool_context=(
            service.get_tool_context(db, user, run) if db is not None else None
        ),
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _owned_or_404(service, db, user, workflow_id):
    run = service.get(db, user, workflow_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found"
        )
    return run


def _workflow_error(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": str(exc), "message": "Workflow is haalat me ye nahi ho sakta."},
    )


@router.post("", response_model=WorkflowRead)
def create_workflow(
    payload: WorkflowCreate,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Brain route (skill/intent) se plan-workflow banao, ya apne steps do.
    Khatarnak step confirmation gate ke saath hi banta hai."""
    try:
        if payload.steps:
            run = service.create_custom(db, current_user, payload)
        else:
            run = service.create_from_intent(db, current_user, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "WORKFLOW_INVALID", "message": str(exc)[:300]},
        ) from None
    response.status_code = status.HTTP_201_CREATED
    return _read(service, current_user, run, db)


@router.get("", response_model=List[WorkflowRead])
def list_workflows(
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    runs = service.list(db, current_user, limit=limit)
    # List par bhi expiry sach dikhe: waiting_external workflow ka
    # command expire ho chuka ho to step/workflow imaandaar failed.
    for run in runs:
        if run.status == "waiting_external":
            service.reconcile_expired(db, current_user, run)
            db.refresh(run)
    return [_read(service, current_user, r) for r in runs]


@router.get("/metrics", response_model=WorkflowMetricsRead)
def workflow_metrics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Apne workflows ki health: kitne poore/fail, kis haalat me atke."""
    metrics = service.metrics(db, current_user)
    metrics.pop("by_status_db", None)
    return metrics


@router.get("/{workflow_id}", response_model=WorkflowRead)
def get_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    run = _owned_or_404(service, db, current_user, workflow_id)
    return _read(service, current_user, run, db)


@router.post("/{workflow_id}/run", response_model=WorkflowRead)
async def run_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
):
    """Workflow chalao/resume karo. Backend-asal tools (market_search,
    compare_offers, analyze_reviews) yahin chalte hain; browser-action
    tools (open_offer, scroll_to_reviews, capture_reviews,
    doctor_search) pending-action command banate hain; command bante
    hi step done nahi hota — step/workflow waiting_external
    (FRONTEND_REPORT_WAIT) rehte hain aur frontend report par hi
    step done/failed hota hai, dependents tab tak nahi chalte.
    Khatarnak step par rukega (waiting_confirmation), bina haan
    execute nahi hoga."""
    run = _owned_or_404(service, db, current_user, workflow_id)
    try:
        run, _ = await service.run(db, current_user, run, ai_provider=ai_provider)
    except ValueError as exc:
        raise _workflow_error(exc) from None
    return _read(service, current_user, run, db)


@router.post("/{workflow_id}/resume", response_model=WorkflowRead)
async def resume_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
):
    """Paused/checkpoint workflow wahin se aage (run ka hi raasta).
    Done steps dobara nahi chalte; pending commands bache rehte hain."""
    return await run_workflow(workflow_id, current_user, db, service, ai_provider)


@router.post("/{workflow_id}/confirm", response_model=WorkflowRead)
def confirm_step(
    workflow_id: uuid.UUID,
    payload: ConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Khatarnak step par haan/na. Haan ke baad run/resume se step chalega;
    na par workflow surakshit cancelled, action kabhi nahi hua."""
    run = _owned_or_404(service, db, current_user, workflow_id)
    try:
        run, _ = service.confirm(
            db, current_user, run, step_id=payload.step_id, approved=payload.approved
        )
    except ValueError as exc:
        raise _workflow_error(exc) from None
    return _read(service, current_user, run, db)


@router.post("/{workflow_id}/pause", response_model=WorkflowRead)
def pause_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    run = _owned_or_404(service, db, current_user, workflow_id)
    try:
        run, _ = service.pause(db, current_user, run)
    except ValueError as exc:
        raise _workflow_error(exc) from None
    return _read(service, current_user, run, db)


@router.post("/{workflow_id}/cancel", response_model=WorkflowRead)
def cancel_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    run = _owned_or_404(service, db, current_user, workflow_id)
    try:
        run, _ = service.cancel(db, current_user, run)
    except ValueError as exc:
        raise _workflow_error(exc) from None
    return _read(service, current_user, run, db)


@router.put("/{workflow_id}/tool-context", response_model=ToolContextRead)
def put_tool_context(
    workflow_id: uuid.UUID,
    payload: ToolContextPut,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Search results state workflow me rakho: query/budget/use-case aur
    frontend ke asal capture kiye offers. market_search/compare_offers/
    open_offer inhi par chalte hain; khaali state par step imaandaar
    fail hota hai, keemat invent nahi hoti."""
    run = _owned_or_404(service, db, current_user, workflow_id)
    return service.put_tool_context(db, current_user, run, payload)


@router.get("/{workflow_id}/tool-context", response_model=ToolContextRead)
def get_tool_context(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    run = _owned_or_404(service, db, current_user, workflow_id)
    return service.get_tool_context(db, current_user, run)


@router.get(
    "/{workflow_id}/pending-actions", response_model=List[PendingActionRead]
)
def list_pending_actions(
    workflow_id: uuid.UUID,
    only_pending: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Frontend executor ke commands, banne ke order me (purana pehle)
    taaki polling par open -> scroll -> capture sahi kram me chale.
    only_pending=true polling ke liye halka raasta hai; expire ho chuke
    command pending me kabhi nahi dikhte. status=pending matlab browser
    action abhi hua NAHI hai; karke report karna hai."""
    run = _owned_or_404(service, db, current_user, workflow_id)
    return [
        service.pending_read(row)
        for row in service.list_pending_actions(
            db, current_user, run, only_pending=only_pending, limit=limit
        )
    ]


@router.post(
    "/{workflow_id}/pending-actions/{action_id}/report",
    response_model=PendingActionRead,
)
def report_pending_action(
    workflow_id: uuid.UUID,
    action_id: uuid.UUID,
    payload: PendingActionReport,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Browser action ka asal result report karo. capture_reviews par
    reviews, open_offer par asal khula https URL, scroll_to_reviews par
    reviews_visible, doctor_search par doctors list zaroor hai.
    success=false imaandaar fail record hota hai. Report step par bhi
    lagta hai: success par step done, fail/expired par step failed
    (dependents cancelled), workflow status dobara hisaab. Dobara
    report 409 (PENDING_ACTION_ALREADY_REPORTED), expired 409
    (PENDING_ACTION_EXPIRED), cancelled 409
    (PENDING_ACTION_CANCELLED), dusre user ka command 404, galat
    report 422 aur command/step waiting hi rehte hain."""
    run = _owned_or_404(service, db, current_user, workflow_id)
    row = service.report_pending_action(
        db, current_user, run, action_id, payload
    )
    return service.pending_read(row)
