"""Workflow orchestration service: engine (shopping_ai.workflow) ko
owner-scoped persisted state se jodta hai.

Tool handlers (Hissa C): market_search/compare_offers/analyze_reviews
backend par asal chalte hain; open_offer/scroll_to_reviews/
capture_reviews/doctor_search frontend executor ke liye pending-action
command banate hain. Command bante hi step done NAHI hota: step aur
workflow waiting_external (pause_code FRONTEND_REPORT_WAIT) rehte
hain, dependents report tak nahi chalte, aur frontend ke asal report
(success/fail/expired) par hi step done/failed hota hai — workflow
status dobara hisaab, white-box record, version bump, persist, sab
report ke saath. Expiry pending-list/workflow-read/run par bhi step
ko imaandaar fail karti hai jahan sambhav ho.
Dangerous (cart/purchase/send/book/delete) confirmation gate ke bina
executor tak pahunchta hi nahi. Gate ke baad send_email/
book_appointment asal integration service se chalte hain (provider
juda na ho to imaandaar stub fail); baaki dangerous ka handler wired
nahi hai to step imaandaar fail hota hai — ho gaya ka jhooth kabhi
nahi. Handlers injectable hain (tests apna handler de sakte hain).
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.workflow import WorkflowPendingAction, WorkflowRun
from app.repositories.workflow_repo import WorkflowRepository
from app.repositories.workflow_tool_repo import WorkflowToolRepository
from app.schemas.tool_flow import (
    OfferInput,
    PendingActionRead,
    PendingActionReport,
    ToolContextPut,
    ToolContextRead,
)
from app.services.review_verdict_service import prepare_reviews
from app.services.text_safety import mask_secrets
from app.services.snapshot_service import SnapshotService
from app.services.workflow_tool_handlers import WorkflowToolHandlers, clean_offers

ToolHandler = Callable[..., Awaitable[object]]


def _uuid_or_none(value) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None


def _principal(user: User):
    from shopping_ai.orchestrator import Principal

    return Principal(owner_id=str(user.id), session_id="workflow")


async def _local_handler(step):
    from shopping_ai.planner import StepOutcome

    if step.tool == "brain_understand":
        return StepOutcome(verified=True, detail="Baat samajh kar plan banaya.")
    if step.tool == "ask_user":
        return StepOutcome(
            verified=False, detail="User ke jawab ka intezaar hai, aage nahi badha."
        )
    if step.tool == "verify_result":
        return StepOutcome(
            verified=True, detail="Jo hua aur jo nahi hua, dono record me saaf hai."
        )
    if step.tool == "emergency_guidance":
        return StepOutcome(
            verified=True, detail="112 (ambulance ke liye 108) par call karne ki jaankari di gayi."
        )
    if step.tool in {"propose_answer", "email_draft"}:
        return StepOutcome(
            verified=True,
            detail="Proposal/draft taiyaar hai; kuch bheja ya book nahi kiya gaya.",
        )
    return StepOutcome(
        verified=False,
        detail=f"'{step.tool}' tool ka asal handler abhi wired nahi hai, "
        "isliye ye step nahi ho paya.",
    )


class WorkflowService:
    def __init__(
        self,
        handlers: dict[str, ToolHandler] | None = None,
        integration_service=None,
    ):
        from shopping_ai.workflow import WorkflowOrchestrator

        self.orchestrator = WorkflowOrchestrator()
        self.repo = WorkflowRepository()
        self.tool_repo = WorkflowToolRepository()
        self.handlers = handlers or {}
        # Dangerous integration steps (send_email/book_appointment) ke
        # liye; None = config se bana asal service (handler banata hai).
        self.integration_service = integration_service

    # ---- banana / padhna ------------------------------------------------
    def create_from_intent(self, db: Session, user: User, payload) -> WorkflowRun:
        from shopping_ai.brain import BrainIntent

        intent = BrainIntent(
            skill=payload.skill,
            intent=payload.intent,
            dangerous_action=payload.dangerous_action,
            requires_confirmation=payload.dangerous_action is not None,
            understood=payload.understood or "Samajh gaya.",
            clarification_question=payload.clarification_question,
        )
        # heard/goal DB me plain secret ke saath kabhi nahi:
        # password/OTP/CVV/PIN mask karke hi state banta hai.
        goal, _ = mask_secrets(payload.goal)
        state = self.orchestrator.create_from_intent(
            _principal(user), intent, goal=goal, heard=goal
        )
        return self._insert(db, user, state)

    def create_custom(self, db: Session, user: User, payload) -> WorkflowRun:
        from shopping_ai.workflow import WorkflowStep

        steps = tuple(
            WorkflowStep(
                step_id=s.step_id,
                title=s.title,
                kind=s.kind,
                tool=s.tool,
                verification=s.verification,
                depends_on=tuple(s.depends_on),
                dangerous_action=s.dangerous_action,
                requires_confirmation=(
                    s.requires_confirmation or s.dangerous_action is not None
                ),
                max_retries=s.max_retries,
                timeout_seconds=s.timeout_seconds,
            )
            for s in payload.steps
        )
        goal, _ = mask_secrets(payload.goal)
        state = self.orchestrator.create_custom(
            _principal(user),
            skill=payload.skill,
            intent_name=payload.intent,
            goal=goal,
            heard=goal,
            understood=payload.understood or "Samajh gaya.",
            steps=steps,
        )
        return self._insert(db, user, state)

    def _insert(self, db: Session, user: User, state) -> WorkflowRun:
        # Roz ka cap: bina seema workflow banakar table bharna band.
        from app.config import get_settings
        from app.repositories.usage_repo import UsageRepository

        count = UsageRepository().increment_and_get_count(
            db,
            user_id=user.id,
            day=datetime.now(timezone.utc).date(),
            key="workflow_daily",
        )
        if count > get_settings().MAX_WORKFLOWS_PER_USER_PER_DAY:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "RATE_LIMITED",
                    "message": "Aaj ke naye workflow ki seema poori ho gayi.",
                },
            )
        run = WorkflowRun(
            user_id=user.id,
            workflow_key=state.workflow_id,
            skill=state.skill,
            intent=state.intent,
            goal=state.goal,
            status=state.status,
            pause_code=state.pause_code,
            version=state.version,
            state_json=state.model_dump_json(),
        )
        return self.repo.create(db, run)

    def get(self, db: Session, user: User, run_id: uuid.UUID) -> WorkflowRun | None:
        return self.repo.get_owned(db, user.id, run_id)

    def list(self, db: Session, user: User, *, limit: int = 50) -> list[WorkflowRun]:
        return self.repo.list_owned(db, user.id, limit=limit)

    def load_state(self, user: User, run: WorkflowRun):
        """Checkpoint se state; owner/version binding har baar verify."""
        from shopping_ai.workflow import WorkflowCheckpoint, WorkflowError

        checkpoint = WorkflowCheckpoint.model_validate_json(
            '{"schema_version":1,"state":' + run.state_json + "}"
        )
        state = checkpoint.state
        if state.principal != _principal(user):
            raise WorkflowError("WORKFLOW_ACCESS_DENIED")
        if state.workflow_id != run.workflow_key or state.version != run.version:
            raise WorkflowError("WORKFLOW_CHECKPOINT_MISMATCH")
        return state

    def _persist(self, db: Session, run: WorkflowRun):
        def persist(state) -> None:
            self.repo.save_state(
                db,
                run,
                status=state.status,
                pause_code=state.pause_code,
                version=state.version,
                state_json=state.model_dump_json(),
            )

        return persist

    # ---- chalana / control ----------------------------------------------
    # Data na milne par fail hue steps dobara koshish ke layak hain jab
    # frontend report/context se data aa jaye (jaise capture report ke
    # baad analyze_reviews). Dangerous/confirmation steps kabhi reset
    # nahi hote.
    # Browser-action steps report fail/expire par failed hote hain;
    # user resume kare to naya command bankar dobara koshish hoti hai
    # (purana failed/expired command kabhi dobara report nahi hota).
    _RETRYABLE_TOOLS = frozenset(
        {
            "market_search",
            "compare_offers",
            "analyze_reviews",
            "open_offer",
            "scroll_to_reviews",
            "capture_reviews",
            "doctor_search",
        }
    )

    def _reset_failed_data_steps(self, db: Session, user: User, run: WorkflowRun, state):
        """Failed workflow par run = data-wale failed steps + unke blocked
        dependents pending karke checkpoint aage badhao. Koi resettable
        step na ho to None (terminal hi rahega, 409)."""
        if state.status != "failed":
            return state
        context = self.tool_repo.load_context_dict(db, user.id, run.id)
        if context.get("user_cancelled"):
            return None
        resettable = [
            s
            for s in state.steps
            if s.status == "failed"
            and s.tool in self._RETRYABLE_TOOLS
            and not s.requires_confirmation
            and s.dangerous_action is None
        ]
        if not resettable:
            return None
        steps = []
        for step in state.steps:
            if step in resettable or (
                step.status == "cancelled"
                and not step.requires_confirmation
                and step.dangerous_action is None
            ):
                steps.append(
                    step.model_copy(
                        update={
                            "status": "pending",
                            "detail": "Data milne ke baad dobara koshish hogi.",
                            "error_code": None,
                        }
                    )
                )
            else:
                steps.append(step)
        from shopping_ai.workflow import WorkflowState

        new_state = WorkflowState.model_validate(
            state.model_dump()
            | {
                "version": state.version + 1,
                "status": "paused",
                "pause_code": "RETRY_AFTER_DATA",
                "steps": [s.model_dump() for s in steps],
            }
        )
        self._persist(db, run)(new_state)
        db.refresh(run)
        return new_state

    async def run(
        self, db: Session, user: User, run: WorkflowRun, ai_provider=None
    ):
        # Expire ho chuka command waiting step ko atka na rakhe: pehle
        # imaandaar fail, phir failed-step retry niyam se naya command
        # ban sakta hai. Report abhi baaki ho to step waiting_external
        # hi rahega aur orchestrator use retry nahi karega.
        self.reconcile_expired(db, user, run)
        db.refresh(run)
        state = self.load_state(user, run)
        state = self._reset_failed_data_steps(db, user, run, state)
        if state is None:
            from shopping_ai.workflow import WorkflowError

            raise WorkflowError("WORKFLOW_TERMINAL")
        # Asal tool handlers is run ke liye bandhe; injected handler
        # (tests) default par jeet-ta hai. Dangerous send_email/
        # book_appointment gate ke baad asal integration service se
        # chalte hain (handler step.confirmed dobara jaanchta hai);
        # baaki dangerous (purchase/cart/delete) _local_handler se
        # imaandaar fail — wired nahi hai to ho gaya ka jhooth nahi.
        tool_handlers = WorkflowToolHandlers(
            db,
            user,
            run,
            ai_provider=ai_provider,
            repo=self.tool_repo,
            integration_service=self.integration_service,
        ).registry()

        async def executor(step):
            handler = self.handlers.get(step.tool) or tool_handlers.get(step.tool)
            if handler is not None:
                return await handler(step)
            return await _local_handler(step)

        result = await self.orchestrator.run(
            state, _principal(user), executor, persist=self._persist(db, run)
        )
        db.refresh(run)
        return run, result

    def confirm(
        self, db: Session, user: User, run: WorkflowRun, *, step_id: str, approved: bool
    ):
        state = self.load_state(user, run)
        result = self.orchestrator.confirm(
            state,
            _principal(user),
            step_id=step_id,
            approved=approved,
            persist=self._persist(db, run),
        )
        db.refresh(run)
        return run, result

    def pause(self, db: Session, user: User, run: WorkflowRun):
        state = self.load_state(user, run)
        result = self.orchestrator.pause(
            state, _principal(user), persist=self._persist(db, run)
        )
        db.refresh(run)
        return run, result

    def cancel(self, db: Session, user: User, run: WorkflowRun):
        state = self.load_state(user, run)
        if state.status in {"done", "failed", "cancelled"}:
            # Terminal workflow ka status imaandaar wahi rahega, par
            # frontend ko diye pending browser commands zaroor band
            # honge aur failed workflow retry se dobara nahi uthega.
            self.tool_repo.cancel_pending_for_run(db, user.id, run.id)
            context = self.tool_repo.load_context_dict(db, user.id, run.id)
            context["user_cancelled"] = True
            self.tool_repo.save_context_dict(db, user.id, run.id, context)
            db.refresh(run)
            return run, state
        result = self.orchestrator.cancel(
            state, _principal(user), persist=self._persist(db, run)
        )
        # Frontend ko diye pending browser commands bhi band: cancelled
        # workflow ka action ab kabhi report/execute nahi hoga.
        self.tool_repo.cancel_pending_for_run(db, user.id, run.id)
        db.refresh(run)
        return run, result

    def metrics(self, db: Session, user: User) -> dict:
        """Apne workflows ki health: kitne poore/fail, kis haalat me atke.

        Total/by_status/stuck poore data par SQL aggregate se (500 ki
        cap ke peeche chhupa nahi); steps_by_status ke liye sabse naye
        500 workflows ka state_json sample hai aur uska size
        `steps_sampled_workflows` me imaandaari se dikhta hai."""
        import json

        by_status = self.repo.status_counts(db, user.id)
        total = sum(by_status.values())
        steps_by_status: dict[str, int] = {}
        sampled = 0
        for raw in self.repo.list_state_json(db, user.id, limit=500):
            sampled += 1
            try:
                steps = json.loads(raw).get("steps") or []
            except (TypeError, ValueError, AttributeError):
                continue
            for step in steps:
                if isinstance(step, dict) and step.get("status"):
                    key = str(step["status"])
                    steps_by_status[key] = steps_by_status.get(key, 0) + 1
        return {
            "total": total,
            "by_status": by_status,
            "done": by_status.get("done", 0),
            "failed": by_status.get("failed", 0),
            "cancelled": by_status.get("cancelled", 0),
            "active": sum(
                by_status.get(s, 0)
                for s in (
                    "pending",
                    "running",
                    "waiting_confirmation",
                    "waiting_external",
                    "paused",
                )
            ),
            "stuck_by_reason": self.repo.stuck_counts(db, user.id),
            "steps_by_status": steps_by_status,
            "steps_sampled_workflows": sampled,
            "success_rate": (by_status.get("done", 0) / total) if total else None,
            "by_status_db": by_status,
        }

    # ---- tool context / pending actions (Hissa C) ------------------------
    def put_tool_context(
        self, db: Session, user: User, run: WorkflowRun, payload: ToolContextPut
    ) -> ToolContextRead:
        """Frontend search state rakho. Sirf diye gaye field badalte hain;
        offers saaf/dedupe/cap hokar rehte hain, URL public https hi."""
        context = self.tool_repo.load_context_dict(db, user.id, run.id)
        if payload.query is not None:
            context["query"] = payload.query.strip()[:500]
        if payload.budget_inr is not None:
            context["budget_inr"] = str(payload.budget_inr)
        if payload.use_case is not None:
            context["use_case"] = payload.use_case.strip()[:500]
        if payload.offers is not None:
            context["offers"] = clean_offers(
                [o.model_dump(mode="json") for o in payload.offers]
            )
            # Naye offers par purani comparison/verdict/opened-offer purane
            # search ki hai; use naye data ka result bolna jhooth hoga.
            context.pop("comparison", None)
            context.pop("verdict", None)
            context.pop("opened_offer", None)
        if payload.selected_offer_index is not None:
            offers = context.get("offers") or []
            if payload.selected_offer_index >= len(offers):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={
                        "code": "TOOL_CONTEXT_INVALID",
                        "message": "selected_offer_index offers ki seema se bahar hai",
                    },
                )
            context["selected_offer_index"] = payload.selected_offer_index
        if payload.reviews is not None:
            usable, _prep = prepare_reviews(payload.reviews)
            context["captured_reviews"] = [
                review.model_dump(mode="json") for review in usable
            ]
            # Naya sample aate hi purane sample ke displayed totals/verdict
            # purane product ke ho sakte hain; unhe naye sample par chipkana
            # jhooth hoga, isliye saaf hata do.
            context.pop("displayed_total_reviews", None)
            context.pop("displayed_average_rating", None)
            context.pop("verdict", None)
        if payload.doctor_query is not None:
            context["doctor_query"] = payload.doctor_query.strip()[:500]
        if payload.doctor_area is not None:
            context["doctor_area"] = payload.doctor_area.strip()[:200]
        if payload.email_draft_id is not None:
            context["email_draft_id"] = str(payload.email_draft_id)
        if payload.appointment_request_id is not None:
            context["appointment_request_id"] = str(
                payload.appointment_request_id
            )
        try:
            self.tool_repo.save_context_dict(db, user.id, run.id, context)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "TOOL_CONTEXT_TOO_LARGE",
                    "message": "Tool context bahut bada hai",
                },
            ) from None
        return self.get_tool_context(db, user, run)

    def get_tool_context(
        self, db: Session, user: User, run: WorkflowRun
    ) -> ToolContextRead:
        row = self.tool_repo.get_context(db, user.id, run.id)
        context = self.tool_repo.load_context_dict(db, user.id, run.id)
        offers = [
            OfferInput.model_validate(o) for o in clean_offers(context.get("offers"))
        ]
        index = context.get("selected_offer_index")
        if not isinstance(index, int) or not (0 <= index < len(offers)):
            index = 0 if offers else None
        return ToolContextRead(
            workflow_id=run.id,
            query=context.get("query"),
            budget_inr=context.get("budget_inr"),
            use_case=context.get("use_case"),
            offers=offers,
            selected_offer_index=index,
            selected_offer=offers[index] if index is not None else None,
            captured_reviews_count=len(context.get("captured_reviews") or []),
            comparison=context.get("comparison"),
            verdict=context.get("verdict"),
            doctor_search=context.get("doctor_search"),
            email_draft_id=_uuid_or_none(context.get("email_draft_id")),
            appointment_request_id=_uuid_or_none(
                context.get("appointment_request_id")
            ),
            updated_at=row.updated_at if row else None,
        )

    def _expire_stale(
        self, db: Session, user: User, run: WorkflowRun
    ) -> None:
        self.tool_repo.expire_stale_for_run(db, user.id, run.id)

    def _sync_external_report(
        self,
        db: Session,
        user: User,
        run: WorkflowRun,
        row: WorkflowPendingAction,
        *,
        success: bool,
        detail: str,
        error_code: str | None = None,
    ) -> None:
        """Pending row ka final result workflow step par lagao.

        Success par step done, fail/expired par step failed aur
        dependents cancelled; workflow status dobara hisaab, white-box
        record, version bump aur persist orchestrator.resolve_external
        ek transition me karta hai. Owner-scope pehle se bandha hai
        (row isi user/run ka hai). State load/resolve na ho paye (purana
        kharab checkpoint, step pehle se terminal) to row ka result
        phir bhi record rehta hai — sync jahan sambhav ho wahan hota
        hai, report kabhi is wajah se fail nahi hota.
        """
        from shopping_ai.workflow import WorkflowError

        try:
            state = self.load_state(user, run)
            self.orchestrator.resolve_external(
                state,
                _principal(user),
                step_id=row.step_id,
                success=success,
                detail=detail,
                error_code=error_code,
                persist=self._persist(db, run),
            )
        except (WorkflowError, ValueError):
            return
        db.refresh(run)

    def reconcile_expired(
        self, db: Session, user: User, run: WorkflowRun
    ) -> None:
        """Expire ho chuke commands ke waiting_external steps ko
        imaandaar failed karo (dependents cancelled, workflow status
        dobara hisaab). List/read/run par chalta hai; maintenance job
        ne pehle expire kiya ho to bhi yahan step sach ho jata hai.
        Legacy done step ko read par nahi chhedte (purana data surakshit;
        us par asal report aaye tabhi sach lagta hai). Dobara chalane
        par kuch nahi badalta: step waiting_external raha hi nahi.
        """
        self._expire_stale(db, user, run)
        expired = self.tool_repo.expired_for_run(db, user.id, run.id)
        if not expired:
            return
        try:
            state = self.load_state(user, run)
        except Exception:
            return
        waiting = {
            s.step_id for s in state.steps if s.status == "waiting_external"
        }
        for row in expired:
            # Retry ke baad step ka naya command pending ho to purana
            # expired row naye waiting step ko fail nahi karega: sirf
            # step ka sabse naya command hi uski haalat tay karta hai.
            latest = self.tool_repo.latest_for_step(
                db, user.id, run.id, row.step_id
            )
            if row.step_id in waiting and latest is not None and latest.id == row.id:
                self._sync_external_report(
                    db,
                    user,
                    run,
                    row,
                    success=False,
                    detail=row.detail
                    or "Command ki samay-seema khatm ho gayi; step dobara chalao.",
                    error_code="PENDING_ACTION_EXPIRED",
                )

    def list_pending_actions(
        self,
        db: Session,
        user: User,
        run: WorkflowRun,
        *,
        only_pending: bool = False,
        limit: int = 50,
    ) -> "list[WorkflowPendingAction]":
        # Expiry sirf row par nahi, step/workflow par bhi imaandaar
        # fail dikhe — polling frontend ko sach mile.
        self.reconcile_expired(db, user, run)
        return self.tool_repo.list_pending(
            db, user.id, run.id, only_pending=only_pending, limit=limit
        )

    @staticmethod
    def pending_read(row: WorkflowPendingAction) -> PendingActionRead:
        import json

        def _load(raw):
            try:
                data = json.loads(raw) if raw else None
            except (TypeError, ValueError):
                return None
            return data if isinstance(data, dict) else None

        return PendingActionRead(
            id=row.id,
            workflow_id=row.workflow_run_id,
            step_id=row.step_id,
            tool=row.tool,  # type: ignore[arg-type]
            status=row.status,  # type: ignore[arg-type]
            command=_load(row.command_json) or {},
            result=_load(row.result_json),
            detail=row.detail,
            expires_at=row.expires_at,
            reported_at=row.reported_at,
            created_at=row.created_at,
        )

    @staticmethod
    def _pending_conflict(row_status: str) -> HTTPException:
        """Dobara report par imaandaar wajah: frontend ko pata chale ki
        command expire hua, cancel hua, ya pehle hi report ho chuka hai
        — teeno ka code alag, teeno 409, purana result kabhi nahi badalta."""
        code = {
            "expired": "PENDING_ACTION_EXPIRED",
            "cancelled": "PENDING_ACTION_CANCELLED",
        }.get(row_status, "PENDING_ACTION_ALREADY_REPORTED")
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": code,
                "message": f"Ye command pehle hi {row_status} hai; "
                "dobara report nahi ho sakta",
            },
        )

    def _finish_or_conflict(
        self, db: Session, row: WorkflowPendingAction, **kwargs
    ) -> WorkflowPendingAction:
        """CAS fail matlab kisi aur report ne pehle jeet liya: 200 ka
        jhooth nahi, imaandaar 409."""
        if not self.tool_repo.finish_pending(db, row, **kwargs):
            db.refresh(row)
            raise self._pending_conflict(row.status)
        return row

    def _finish_and_sync(
        self,
        db: Session,
        user: User,
        run: WorkflowRun,
        row: WorkflowPendingAction,
        *,
        success: bool,
        error_code: str | None = None,
        **kwargs,
    ) -> WorkflowPendingAction:
        """Row final karo aur wahi sach workflow step par lagao:
        success -> step done, fail -> step failed + dependents
        cancelled, workflow status dobara hisaab, record + version."""
        finished = self._finish_or_conflict(db, row, **kwargs)
        self._sync_external_report(
            db,
            user,
            run,
            finished,
            success=success,
            detail=finished.detail
            or (
                "Frontend report mila: action ho gaya."
                if success
                else "Frontend ne bataya ki action nahi ho paya."
            ),
            error_code=error_code,
        )
        return finished

    def report_pending_action(
        self,
        db: Session,
        user: User,
        run: WorkflowRun,
        action_id: uuid.UUID,
        payload: PendingActionReport,
    ) -> WorkflowPendingAction:
        """Frontend ka asal result record karo aur workflow step par
        lagao: success par step done (dependents ab chal sakte hain),
        fail/expired par step failed (dependents cancelled), workflow
        status dobara hisaab, white-box record, version bump, persist.
        Validation tool ke hisaab se: capture par reviews zaroor, open
        par asal https URL, scroll par reviews dikhna zaroor. Galat
        report 422 (step waiting_external hi rehta hai), dobara report
        409, expired 409 — purana result kabhi overwrite nahi hota.
        Owner-scope: dusre user ka command 404."""
        row = self.tool_repo.get_pending_owned(db, user.id, run.id, action_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "PENDING_ACTION_NOT_FOUND",
                    "message": "Pending action not found",
                },
            )
        if row.status != "pending":
            raise self._pending_conflict(row.status)
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < datetime.now(timezone.utc):
            # Expired report 409 hai, par step/workflow imaandaar fail
            # zaroor hoga — waiting_external atka nahi rahega.
            finished = self.tool_repo.finish_pending(
                db,
                row,
                status="expired",
                result=None,
                detail="Command ki samay-seema khatm ho gayi; step dobara chalao.",
            )
            if not finished:
                db.refresh(row)
                raise self._pending_conflict(row.status)
            self._sync_external_report(
                db,
                user,
                run,
                row,
                success=False,
                detail=row.detail
                or "Command ki samay-seema khatm ho gayi; step dobara chalao.",
                error_code="PENDING_ACTION_EXPIRED",
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "PENDING_ACTION_EXPIRED",
                    "message": "Command expired hai; step dobara chalao",
                },
            )

        if not payload.success:
            return self._finish_and_sync(
                db,
                user,
                run,
                row,
                success=False,
                error_code="FRONTEND_REPORT_FAILED",
                status="failed",
                result={"success": False},
                detail=payload.detail
                or "Frontend ne bataya ki action nahi ho paya.",
            )

        context = self.tool_repo.load_context_dict(db, user.id, run.id)
        result: dict = {"success": True}
        detail = payload.detail

        def _invalid(message: str):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": "REPORT_INVALID", "message": message},
            )

        if row.tool == "open_offer":
            url = SnapshotService.public_product_url(payload.opened_url)
            if not url:
                _invalid("open_offer report me asal khula https URL zaroor do")
            result["opened_url"] = url
            context["opened_offer"] = {
                "url": url,
                "opened_at": datetime.now(timezone.utc).isoformat(),
                "source": "frontend_report",
            }
            detail = detail or "Offer page frontend par khul gaya (report mila)."
        elif row.tool == "scroll_to_reviews":
            if payload.reviews_visible is None:
                _invalid("scroll report me reviews_visible zaroor batao")
            if not payload.reviews_visible:
                return self._finish_and_sync(
                    db,
                    user,
                    run,
                    row,
                    success=False,
                    error_code="FRONTEND_REPORT_FAILED",
                    status="failed",
                    result={"success": False, "reviews_visible": False},
                    detail=detail
                    or "Scroll ke baad bhi reviews section nahi dikha.",
                )
            result["reviews_visible"] = True
            detail = detail or "Reviews section dikh gaya (report mila)."
        elif row.tool == "capture_reviews":
            if not payload.reviews:
                _invalid("capture_reviews report me reviews zaroor bhejo")
            usable, prep = prepare_reviews(payload.reviews)
            if not usable:
                _invalid("Capture kiye reviews me koi usable review nahi hai")
            context["captured_reviews"] = [
                r.model_dump(mode="json") for r in usable
            ]
            if payload.displayed_total_reviews is not None:
                context["displayed_total_reviews"] = (
                    payload.displayed_total_reviews
                )
            if payload.displayed_average_rating is not None:
                context["displayed_average_rating"] = str(
                    payload.displayed_average_rating
                )
            result.update(
                {
                    "reviews_captured": len(usable),
                    "reviews_received": prep["received"],
                    "duplicates_removed": prep["duplicates_removed"],
                    "truncated": prep["truncated"],
                }
            )
            detail = detail or (
                f"{len(usable)} reviews capture hue (frontend report)."
            )
        elif row.tool == "doctor_search":
            if payload.doctors is None:
                _invalid("doctor_search report me doctors list zaroor bhejo")
            from app.services.review_service import strip_html_and_control_chars

            doctors = []
            seen_doctors = set()
            for doctor in payload.doctors:
                name = strip_html_and_control_chars(doctor.name)
                if not name:
                    continue
                entry = doctor.model_dump(mode="json")
                entry["name"] = name[:200]
                for field, cap in (
                    ("specialty", 200),
                    ("area", 200),
                    ("distance_text", 50),
                ):
                    cleaned = strip_html_and_control_chars(
                        entry.get(field) or ""
                    )
                    entry[field] = cleaned[:cap] or None
                source_url = entry.get("source_url")
                entry["source_url"] = None
                if source_url:
                    from urllib.parse import urlsplit

                    try:
                        parsed = urlsplit(source_url)
                    except ValueError:
                        parsed = None
                    if (
                        parsed is not None
                        and parsed.scheme == "https"
                        and not parsed.username
                        and not parsed.password
                        and (
                            parsed.hostname == "google.com"
                            or (parsed.hostname or "").endswith(".google.com")
                            or (parsed.hostname or "").startswith("google.")
                            or ".google." in (parsed.hostname or "")
                        )
                        and parsed.path.startswith("/maps")
                    ):
                        entry["source_url"] = source_url[:2000]
                key = (
                    entry["name"].casefold(),
                    (entry.get("area") or "").casefold(),
                )
                if key in seen_doctors:
                    continue
                seen_doctors.add(key)
                doctors.append(entry)
            search = context.get("doctor_search") or {}
            search.update(
                {
                    "results": doctors,
                    "source": "frontend_capture",
                    "reported_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            context["doctor_search"] = search
            result["doctors_found"] = len(doctors)
            detail = detail or (
                f"{len(doctors)} doctor result frontend se mile "
                "(backend ne verify nahi kiye)."
            )
        else:  # pragma: no cover - DB check constraint rokta hai
            _invalid("Unknown pending action tool")

        self.tool_repo.save_context_dict(db, user.id, run.id, context)
        return self._finish_and_sync(
            db, user, run, row, success=True,
            status="reported", result=result, detail=detail,
        )
