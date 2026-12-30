"""Orchestration layer: brain route -> plan -> multi-step workflow state machine.

Existing hisso ko jodta hai, duplicate nahi karta:
- ``brain.BrainIntent`` skill/intent/dangerous-action ka source hai.
- ``planner.BoundedPlanner`` goal se bounded plan banata hai; ye module us
  plan ko dependency-aware workflow me badalta hai.
- ``checkpoint`` ke size/owner niyam checkpoint dump/load me reuse hote hain.
- ``orchestrator.Principal`` owner pehchan hai.

Niyam:
- Har step: pending/running/waiting_confirmation/waiting_external/
  done/failed/cancelled. waiting_external matlab command frontend/
  browser executor ko gaya hai aur uske report ka intezaar hai — kaam
  abhi hua NAHI hai, step done bilkul nahi dikhega. Report aane par
  hi step done/failed hota hai (resolve_external); tab tak na retry,
  na dependents.
- Workflow bhi waiting_external rehta hai (pause_code
  FRONTEND_REPORT_WAIT) jab tak bahar ka report na aaye.
- Independent steps seemit parallel (max_parallel), dependent steps kram me.
- Har step par bounded retry + timeout; timeout bhi ek failed koshish hai.
- Khatarnak step (cart/purchase/send/book/delete) bina explicit haan ke
  executor ko kabhi nahi jata; mana karne par workflow surakshit rukta hai.
- Har transition par version badhta hai aur persist callback chalta hai,
  taaki beech me band/restart ho to checkpoint se wahin se resume ho.
  Crash ke samay ``running`` bache steps resume par pending ho jate hain
  (attempts bache rehte hain, kaam dobara hoga — idempotency executor ki
  zimmedari hai, isliye khatarnak step dobara bina haan nahi chalta:
  confirmed flag bhi checkpoint me rehta hai).
- Har step ka white-box record: suna/samjha/kar raha/ho gaya/nahi ho paya.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal, Self
from uuid import uuid4

from pydantic import Field, model_validator

from shopping_ai.brain import BrainIntent, WhiteBoxRecord
from shopping_ai.checkpoint import MAX_CHECKPOINT_BYTES
from shopping_ai.models import Contract, Identifier, ShortText
from shopping_ai.orchestrator import Principal
from shopping_ai.planner import BoundedPlanner, Plan, PlanStep, StepOutcome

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
DangerousWorkflowAction = Literal[
    "add_to_cart", "purchase", "send_email", "book_appointment", "delete"
]
TERMINAL_WORKFLOW = frozenset({"done", "failed", "cancelled"})
TERMINAL_STEP = frozenset({"done", "failed", "cancelled"})

# Brain route (skill) + step kind -> tool chunav. Tool asal me chalana
# executor/handler ka kaam hai; yahan sirf saaf chunav record hota hai.
_TOOL_FOR_KIND = {
    "understand": "brain_understand",
    "ask": "ask_user",
    "verify": "verify_result",
    "propose": "propose_answer",
}
_TOOL_FOR_SKILL_KIND = {
    ("shopping", "search"): "market_search",
    ("shopping", "compare"): "compare_offers",
    ("shopping", "propose"): "propose_answer",
    ("email", "propose"): "email_draft",
    ("doctor", "search"): "doctor_search",
    ("emergency", "propose"): "emergency_guidance",
    ("form", "ask"): "form_saathi",
}


def tool_for_step(skill: str, kind: str, dangerous_action: str | None) -> str:
    if dangerous_action:
        return dangerous_action
    return _TOOL_FOR_SKILL_KIND.get((skill, kind), _TOOL_FOR_KIND.get(kind, "propose_answer"))


class WorkflowStep(Contract):
    step_id: Identifier
    title: ShortText
    kind: ShortText
    tool: Identifier
    verification: ShortText
    depends_on: tuple[Identifier, ...] = ()
    dangerous_action: DangerousWorkflowAction | None = None
    requires_confirmation: bool = False
    confirmed: bool = False
    status: StepStatus = "pending"
    attempts: int = Field(default=0, ge=0, le=50)
    max_retries: int = Field(default=2, ge=0, le=5)
    timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    detail: ShortText | None = None
    error_code: Identifier | None = None

    @model_validator(mode="after")
    def dangerous_is_gated(self) -> Self:
        if self.dangerous_action is not None and not self.requires_confirmation:
            raise ValueError("Dangerous step must require confirmation")
        if self.step_id in self.depends_on:
            raise ValueError("Step cannot depend on itself")
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError("Duplicate dependencies")
        return self


class StepRecord(Contract):
    """Frontend ko dikhane layak white-box record, har step ke liye."""

    seq: int = Field(ge=1)
    step_id: Identifier
    status: StepStatus
    attempt: int = Field(ge=0, le=50)
    white_box: WhiteBoxRecord


class WorkflowState(Contract):
    workflow_id: Identifier
    principal: Principal
    version: int = Field(default=0, ge=0)
    status: WorkflowStatus = "pending"
    skill: ShortText
    intent: ShortText
    goal: ShortText
    heard: Annotated[str, Field(min_length=1, max_length=2000)]
    understood: Annotated[str, Field(min_length=1, max_length=500)]
    steps: tuple[WorkflowStep, ...] = Field(min_length=1, max_length=30)
    records: tuple[StepRecord, ...] = Field(default=(), max_length=500)
    pause_code: Identifier | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        ids = [s.step_id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate step ids")
        known = set(ids)
        for step in self.steps:
            unknown = set(step.depends_on) - known
            if unknown:
                raise ValueError(f"Unknown dependencies: {sorted(unknown)}")
        # Cycle check (Kahn): bache hue nodes matlab cycle.
        remaining = {s.step_id: set(s.depends_on) for s in self.steps}
        progressed = True
        while remaining and progressed:
            progressed = False
            for step_id in [k for k, deps in remaining.items() if not deps]:
                del remaining[step_id]
                for deps in remaining.values():
                    deps.discard(step_id)
                progressed = True
        if remaining:
            raise ValueError("Workflow steps contain a dependency cycle")
        return self

    def step(self, step_id: str) -> WorkflowStep:
        for step in self.steps:
            if step.step_id == step_id:
                return step
        raise WorkflowError("STEP_NOT_FOUND")


class WorkflowError(ValueError):
    """Stable codes; untrusted content kabhi reflect nahi hota."""


Executor = Callable[[WorkflowStep], Awaitable[StepOutcome]]
Persist = Callable[[WorkflowState], None]
Control = Callable[[], str | None]  # "pause" | "cancel" | None


class WorkflowOrchestrator:
    def __init__(
        self,
        *,
        max_parallel: int = 3,
        max_retries_per_step: int = 2,
        step_timeout_seconds: float = 30.0,
        planner: BoundedPlanner | None = None,
    ):
        if not 1 <= max_parallel <= 8:
            raise ValueError("max_parallel out of bounds (1..8)")
        if not 0 <= max_retries_per_step <= 5:
            raise ValueError("max_retries_per_step out of bounds (0..5)")
        if not 0 < step_timeout_seconds <= 300:
            raise ValueError("step_timeout_seconds out of bounds")
        self.max_parallel = max_parallel
        self.max_retries_per_step = max_retries_per_step
        self.step_timeout_seconds = step_timeout_seconds
        self.planner = planner or BoundedPlanner(max_retries_per_step=max_retries_per_step)

    # ---- banana -------------------------------------------------------
    def create_from_intent(
        self, principal: Principal, intent: BrainIntent, *, goal: str, heard: str
    ) -> WorkflowState:
        """Brain route ke aadhar par skill/tool chunav + planner plan."""
        plan = self.planner.plan_for(intent, goal=goal[:500])
        return self.create_from_plan(
            principal,
            plan,
            intent_name=intent.intent,
            heard=heard[:2000],
            understood=intent.understood,
        )

    def create_from_plan(
        self,
        principal: Principal,
        plan: Plan,
        *,
        intent_name: str,
        heard: str,
        understood: str,
    ) -> WorkflowState:
        # Planner plan kramik hai: har step pichhle par nirbhar, siwaye
        # search/compare jaise hisso ke bhi — asal kram planner ne tay kiya.
        steps: list[WorkflowStep] = []
        previous: str | None = None
        for plan_step in plan.steps:
            steps.append(self._step_from_plan(plan.skill, plan_step, previous))
            previous = plan_step.step_id
        return WorkflowState(
            workflow_id=uuid4().hex,
            principal=principal,
            skill=plan.skill,
            intent=intent_name,
            goal=plan.goal,
            heard=heard,
            understood=understood,
            steps=tuple(steps),
        )

    def _step_from_plan(
        self, skill: str, plan_step: PlanStep, previous: str | None
    ) -> WorkflowStep:
        return WorkflowStep(
            step_id=plan_step.step_id,
            title=plan_step.title,
            kind=plan_step.kind,
            # Referential tool step ka asal tool naam (open_offer/
            # scroll_to_reviews/...) hi rakho: use propose_answer bana
            # dene se browser action bina hue done dikhta tha. Asal
            # tool handler ya to waiting_external dega ya imaandaar
            # fail — fake done kabhi nahi.
            tool=plan_step.tool or tool_for_step(skill, plan_step.kind, plan_step.dangerous_action),
            verification=plan_step.verification,
            depends_on=(previous,) if previous else (),
            dangerous_action=plan_step.dangerous_action,
            requires_confirmation=plan_step.requires_confirmation,
            max_retries=self.max_retries_per_step,
            timeout_seconds=self.step_timeout_seconds,
        )

    def create_custom(
        self,
        principal: Principal,
        *,
        skill: str,
        intent_name: str,
        goal: str,
        heard: str,
        understood: str,
        steps: tuple[WorkflowStep, ...],
    ) -> WorkflowState:
        """Caller ke diye steps (depends_on ke saath); DAG yahin validate."""
        if not steps:
            raise WorkflowError("WORKFLOW_EMPTY")
        return WorkflowState(
            workflow_id=uuid4().hex,
            principal=principal,
            skill=skill,
            intent=intent_name,
            goal=goal[:500],
            heard=heard[:2000],
            understood=understood[:500],
            steps=steps,
        )

    # ---- state transitions --------------------------------------------
    @staticmethod
    def _check(state: WorkflowState, principal: Principal) -> WorkflowState:
        state = WorkflowState.model_validate(state.model_dump(warnings=False))
        if state.principal != principal:
            raise WorkflowError("WORKFLOW_ACCESS_DENIED")
        return state

    def _transition(
        self,
        state: WorkflowState,
        *,
        persist: Persist | None = None,
        status: WorkflowStatus | None = None,
        pause_code: str | None = ...,
        steps: tuple[WorkflowStep, ...] | None = None,
        record: tuple[WorkflowStep, str, str | None, str | None] | None = None,
    ) -> WorkflowState:
        records = state.records
        # Records bounded hain (500): cap bhar jaye to naya record chhod
        # do, par state transition kabhi crash na ho — step ki asal
        # haalat record se zyada zaroori hai.
        if record is not None and len(records) < 500:
            step, doing, done, failed = record
            records = records + (
                StepRecord(
                    seq=len(records) + 1,
                    step_id=step.step_id,
                    status=step.status,
                    attempt=step.attempts,
                    white_box=WhiteBoxRecord(
                        heard=state.heard,
                        understood=state.understood,
                        doing=doing[:500],
                        done=done[:500] if done else None,
                        failed=failed[:500] if failed else None,
                    ),
                ),
            )
        updates: dict = {"version": state.version + 1, "records": records}
        if status is not None:
            updates["status"] = status
        if pause_code is not ...:
            updates["pause_code"] = pause_code
        if steps is not None:
            updates["steps"] = steps
        new_state = WorkflowState.model_validate(state.model_dump() | updates)
        if persist is not None:
            persist(new_state)
        return new_state

    @staticmethod
    def _replace(
        state: WorkflowState, updated: dict[str, WorkflowStep]
    ) -> tuple[WorkflowStep, ...]:
        return tuple(updated.get(s.step_id, s) for s in state.steps)

    # ---- chalana --------------------------------------------------------
    async def run(
        self,
        state: WorkflowState,
        principal: Principal,
        executor: Executor,
        *,
        persist: Persist | None = None,
        control: Control | None = None,
    ) -> WorkflowState:
        """Workflow aage badhao jab tak done/failed/cancelled/paused/
        waiting_confirmation/waiting_external na ho. Checkpoint se
        resume bhi yahi hai: done steps dobara nahi chalte, crash-bache
        running steps pending hokar dobara koshish karte hain.
        waiting_external step kabhi retry nahi hota aur uske dependents
        report aane tak nahi chalte; haan, independent taiyaar steps
        aage badh sakte hain. Koi taiyaar step na ho to waiting_external
        state jaisa hai waisa wapas (version bhi nahi badhta)."""
        state = self._check(state, principal)
        if state.status in TERMINAL_WORKFLOW:
            raise WorkflowError("WORKFLOW_TERMINAL")
        if state.status == "waiting_confirmation" and not any(
            s.status == "pending" and s.confirmed for s in state.steps
        ):
            raise WorkflowError("WORKFLOW_WAITING_CONFIRMATION")
        if state.status == "waiting_external":
            ready = self._ready_steps(state)
            if not any(not self._needs_gate(s) for s in ready):
                if not ready:
                    # Sirf bahar ke report ka intezaar hai: kuch chalana
                    # nahi hai, waiting step ko chhuo bhi mat.
                    return state
                # Sirf khatarnak step taiyaar hai: use confirmation par
                # rakho, par workflow waiting_external hi rahega kyunki
                # bahar ka command pehle se gaya hua hai.
                updated = {
                    s.step_id: s.model_copy(update={"status": "waiting_confirmation"})
                    for s in ready
                }
                first = ready[0]
                return self._transition(
                    state,
                    persist=persist,
                    status="waiting_external",
                    pause_code="FRONTEND_REPORT_WAIT",
                    steps=self._replace(state, updated),
                    record=(
                        updated[first.step_id],
                        f"{first.title}: tumhari haan ka intezaar kar raha hoon.",
                        None,
                        "Confirmation nahi mila, isliye ye action nahi kiya.",
                    ),
                )
        # Crash recovery: running bacha step asal me poora hua ya nahi,
        # pata nahi — pending karke dobara; khatarnak ho to confirmed
        # flag checkpoint me hai, bina haan wala kabhi running hua hi nahi.
        latest = [state]
        outer_persist = persist

        def tracked(new_state: WorkflowState) -> None:
            latest[0] = new_state
            if outer_persist is not None:
                outer_persist(new_state)

        persist = tracked
        recovered = {
            s.step_id: s.model_copy(update={"status": "pending"})
            for s in state.steps
            if s.status == "running"
        }
        state = self._transition(
            state,
            persist=persist,
            status="running",
            pause_code=None,
            steps=self._replace(state, recovered) if recovered else None,
        )
        try:
            while True:
                signal = control() if control is not None else None
                if signal == "cancel":
                    return self._cancel_all(state, persist, code="USER_CANCELLED")
                if signal == "pause":
                    return self._transition(
                        state, persist=persist, status="paused", pause_code="USER_PAUSED"
                    )
                ready = self._ready_steps(state)
                if not ready:
                    return self._finish(state, persist)
                safe = [s for s in ready if not self._needs_gate(s)]
                gated = [s for s in ready if self._needs_gate(s)]
                if not safe:
                    # Sirf khatarnak step taiyaar hai: haan ka intezaar.
                    # Bahar ka command pehle se gaya ho to workflow
                    # waiting_external hi dikhega (report pehle resolve
                    # hoga), gated step waiting_confirmation par rahega.
                    updated = {
                        s.step_id: s.model_copy(update={"status": "waiting_confirmation"})
                        for s in gated
                    }
                    first = gated[0]
                    waiting = updated[first.step_id]
                    external_waiting = any(s.status == "waiting_external" for s in state.steps)
                    return self._transition(
                        state,
                        persist=persist,
                        status=("waiting_external" if external_waiting else "waiting_confirmation"),
                        pause_code=(
                            "FRONTEND_REPORT_WAIT" if external_waiting else "CONFIRMATION_REQUIRED"
                        ),
                        steps=self._replace(state, updated),
                        record=(
                            waiting,
                            f"{first.title}: tumhari haan ka intezaar kar raha hoon.",
                            None,
                            "Confirmation nahi mila, isliye ye action nahi kiya.",
                        ),
                    )
                batch = safe[: self.max_parallel]
                state = await self._run_batch(state, batch, executor, persist)
        except asyncio.CancelledError:
            # Beech me band: checkpoint par cancelled saaf likho, phir
            # cancellation aage badhao (chhupao mat).
            self._cancel_all(latest[0], persist, code="RUN_INTERRUPTED")
            raise

    @staticmethod
    def _needs_gate(step: WorkflowStep) -> bool:
        return step.requires_confirmation and not step.confirmed

    @staticmethod
    def _ready_steps(state: WorkflowState) -> list[WorkflowStep]:
        by_id = {s.step_id: s for s in state.steps}
        return [
            s
            for s in state.steps
            if s.status == "pending" and all(by_id[dep].status == "done" for dep in s.depends_on)
        ]

    async def _run_batch(
        self,
        state: WorkflowState,
        batch: list[WorkflowStep],
        executor: Executor,
        persist: Persist | None,
    ) -> WorkflowState:
        running = {s.step_id: s.model_copy(update={"status": "running"}) for s in batch}
        state = self._transition(state, persist=persist, steps=self._replace(state, running))
        results = await asyncio.gather(*(self._run_step(s, executor) for s in batch))
        for step, outcome, attempts, error_code in results:
            # waiting_external: command bahar gaya, report baaki hai.
            # Step done bilkul nahi, error bhi nahi — intezaar hai.
            if outcome.waiting_external:
                step_status = "waiting_external"
            elif outcome.verified:
                step_status = "done"
            else:
                step_status = "failed"
            finished = step.model_copy(
                update={
                    "status": step_status,
                    "attempts": step.attempts + attempts,
                    "detail": outcome.detail[:500],
                    "error_code": (
                        None if outcome.verified or outcome.waiting_external else error_code
                    ),
                }
            )
            state = self._transition(
                state,
                persist=persist,
                steps=self._replace(state, {step.step_id: finished}),
                record=(
                    finished,
                    (
                        f"{step.title} ({step.tool}): command bahar diya "
                        f"gaya hai, report ka intezaar hai. {outcome.detail}"
                    )[:500]
                    if outcome.waiting_external
                    else f"{step.title} ({step.tool})",
                    outcome.detail if outcome.verified else None,
                    None
                    if outcome.verified or outcome.waiting_external
                    else f"{attempts} koshish ke baad bhi nahi ho paya: {outcome.detail}",
                ),
            )
        # Failed step ke dependents kabhi nahi chal sakte: cancelled.
        state = self._cancel_blocked(state, persist)
        return state

    async def _run_step(
        self, step: WorkflowStep, executor: Executor
    ) -> tuple[WorkflowStep, StepOutcome, int, str | None]:
        attempts = 0
        error_code: str | None = None
        outcome = StepOutcome(verified=False, detail="koi koshish nahi hui")
        while attempts <= step.max_retries:
            attempts += 1
            try:
                async with asyncio.timeout(step.timeout_seconds):
                    outcome = StepOutcome.model_validate(await executor(step))
                error_code = (
                    None if outcome.verified or outcome.waiting_external else "STEP_NOT_VERIFIED"
                )
            except TimeoutError:
                outcome = StepOutcome(
                    verified=False,
                    detail=f"step {step.timeout_seconds:g} second me poora nahi hua (timeout)",
                )
                error_code = "STEP_TIMEOUT"
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # executor galti = step fail, chhupana nahi
                outcome = StepOutcome(
                    verified=False, detail=f"Executor error: {type(exc).__name__}"
                )
                error_code = "STEP_EXECUTOR_ERROR"
            # waiting_external par retry bilkul nahi: command pehle se
            # bahar gaya hai, dobara bhejna duplicate action hoga.
            if outcome.verified or outcome.waiting_external:
                break
        return step, outcome, attempts, error_code

    def _cancel_blocked(self, state: WorkflowState, persist: Persist | None) -> WorkflowState:
        while True:
            by_id = {s.step_id: s for s in state.steps}
            blocked = [
                s
                for s in state.steps
                if s.status in {"pending", "waiting_confirmation"}
                and any(by_id[dep].status in {"failed", "cancelled"} for dep in s.depends_on)
            ]
            if not blocked:
                return state
            updated = {
                s.step_id: s.model_copy(
                    update={
                        "status": "cancelled",
                        "detail": "Pichhla step nahi ho paya, isliye ye roka gaya.",
                        "error_code": "DEPENDENCY_FAILED",
                    }
                )
                for s in blocked
            }
            first = blocked[0]
            state = self._transition(
                state,
                persist=persist,
                steps=self._replace(state, updated),
                record=(
                    updated[first.step_id],
                    first.title,
                    None,
                    "Pichhla step nahi ho paya, isliye ye step roka gaya.",
                ),
            )

    @staticmethod
    def _status_for(
        steps: tuple[WorkflowStep, ...], current: WorkflowState
    ) -> tuple[WorkflowStatus, str | None]:
        """Steps ki asal haalat se workflow status dobara hisaab.

        Kram: sab done -> done; koi waiting_external -> waiting_external
        (bahar ka command gaya hua hai, report resolve hue bina workflow
        khatm nahi mana jayega — parallel branch fail bhi ho to pehle
        report); taiyaar pending step bacha ho -> pending (parallel
        branch fail bhi ho to dependent pehle chalega, aakhir me failed
        sach dikhega); koi failed -> failed; koi waiting_confirmation
        -> waiting_confirmation; pending bache par koi taiyaar nahi ->
        paused NO_READY_STEP. User ne pause kiya ho to report aane se
        pause khud nahi khulta: pending/waiting haalat me paused hi
        rahega, done/failed asal sach dikhega.
        """
        if all(s.status == "done" for s in steps):
            return "done", None
        by_id = {s.step_id: s for s in steps}
        ready_pending = any(
            s.status == "pending" and all(by_id[dep].status == "done" for dep in s.depends_on)
            for s in steps
        )
        if any(s.status == "waiting_external" for s in steps):
            status: WorkflowStatus = "waiting_external"
            code: str | None = "FRONTEND_REPORT_WAIT"
        elif ready_pending:
            status, code = "pending", None
        elif any(s.status == "failed" for s in steps):
            status, code = "failed", "STEP_FAILED"
        elif any(s.status == "waiting_confirmation" for s in steps):
            status, code = "waiting_confirmation", "CONFIRMATION_REQUIRED"
        elif any(s.status == "pending" for s in steps):
            status, code = "paused", "NO_READY_STEP"
        elif current.status in TERMINAL_WORKFLOW:
            return current.status, current.pause_code
        else:  # sirf cancelled/done mix, koi failed nahi
            status, code = "cancelled", current.pause_code or "USER_CANCELLED"
        if current.status == "paused" and status in {
            "pending",
            "waiting_external",
            "waiting_confirmation",
        }:
            return "paused", "USER_PAUSED"
        return status, code

    def _finish(self, state: WorkflowState, persist: Persist | None) -> WorkflowState:
        # Koi ready step nahi bacha: status steps ke sach se hisaab.
        status, code = self._status_for(state.steps, state)
        return self._transition(state, persist=persist, status=status, pause_code=code)

    def resolve_external(
        self,
        state: WorkflowState,
        principal: Principal,
        *,
        step_id: str,
        success: bool,
        detail: str,
        error_code: str | None = None,
        persist: Persist | None = None,
    ) -> WorkflowState:
        """Bahar gaye command ka asal report step par lagao.

        Success: step done, dependents ab run() se chal sakte hain.
        Fail/expired: step failed, uske dependents cancelled. Workflow
        status steps se dobara hisaab hota hai (done/failed/
        waiting_external/waiting_confirmation/pending; user-paused ho
        to pause barkarar), white-box record judta hai, version badhta
        hai aur persist chalta hai — sab ek hi transition me.

        Purana data surakshit: pehle ke version me command bante hi
        step done dikhta tha; aise legacy done step par report aaye to
        success par done hi rahega aur fail par imaandaar failed ho
        jayega. Jo step waiting_external/done hi nahi hai us par
        STEP_NOT_WAITING_EXTERNAL — galat report state nahi bigaadta.
        """
        state = self._check(state, principal)
        step = state.step(step_id)
        if step.status not in {"waiting_external", "done"}:
            raise WorkflowError("STEP_NOT_WAITING_EXTERNAL")
        resolved = step.model_copy(
            update={
                "status": "done" if success else "failed",
                "detail": detail[:500],
                "error_code": None if success else (error_code or "FRONTEND_REPORT_FAILED"),
            }
        )
        updated = {step_id: resolved}
        if not success:
            # Dependents (transitive) kabhi nahi chal sakte: cancelled.
            while True:
                merged = {s.step_id: updated.get(s.step_id, s) for s in state.steps}
                blocked = [
                    s
                    for s in merged.values()
                    if s.status in {"pending", "waiting_confirmation"}
                    and any(merged[dep].status in {"failed", "cancelled"} for dep in s.depends_on)
                ]
                if not blocked:
                    break
                for s in blocked:
                    updated[s.step_id] = s.model_copy(
                        update={
                            "status": "cancelled",
                            "detail": "Pichhla step nahi ho paya, isliye ye roka gaya.",
                            "error_code": "DEPENDENCY_FAILED",
                        }
                    )
        steps = self._replace(state, updated)
        status, code = self._status_for(steps, state)
        return self._transition(
            state,
            persist=persist,
            status=status,
            pause_code=code,
            steps=steps,
            record=(
                resolved,
                f"{step.title} ({step.tool}): frontend report mila.",
                detail[:500] if success else None,
                None if success else detail[:500],
            ),
        )

    def _cancel_all(
        self, state: WorkflowState, persist: Persist | None, *, code: str
    ) -> WorkflowState:
        updated = {
            s.step_id: s.model_copy(update={"status": "cancelled", "error_code": code})
            for s in state.steps
            if s.status not in TERMINAL_STEP
        }
        return self._transition(
            state,
            persist=persist,
            status="cancelled",
            pause_code=code,
            steps=self._replace(state, updated),
        )

    # ---- user control ---------------------------------------------------
    def confirm(
        self,
        state: WorkflowState,
        principal: Principal,
        *,
        step_id: str,
        approved: bool,
        persist: Persist | None = None,
    ) -> WorkflowState:
        """Haan: step pending+confirmed, run() se aage badhega.
        Na: step + baaki sab surakshit cancelled, executor kabhi nahi chala."""
        state = self._check(state, principal)
        if state.status in TERMINAL_WORKFLOW:
            raise WorkflowError("WORKFLOW_TERMINAL")
        step = state.step(step_id)
        if step.status != "waiting_confirmation" or not step.requires_confirmation:
            raise WorkflowError("STEP_NOT_WAITING_CONFIRMATION")
        if approved:
            confirmed = step.model_copy(update={"status": "pending", "confirmed": True})
            steps = self._replace(state, {step_id: confirmed})
            # Bahar ka command pehle se gaya ho to haan ke baad bhi
            # workflow waiting_external hi rahega; warna pending.
            status, code = self._status_for(steps, state)
            return self._transition(
                state,
                persist=persist,
                status=status,
                pause_code=code,
                steps=steps,
                record=(
                    confirmed,
                    f"{step.title}: tumne haan kaha, ab ye step chalega.",
                    "Confirmation mil gaya.",
                    None,
                ),
            )
        denied = step.model_copy(
            update={
                "status": "cancelled",
                "detail": "Tumne mana kiya, ye action nahi kiya gaya.",
                "error_code": "CONFIRMATION_DENIED",
            }
        )
        state = self._transition(
            state,
            persist=persist,
            steps=self._replace(state, {step_id: denied}),
            record=(
                denied,
                step.title,
                None,
                "Tumne mana kiya, isliye ye action nahi kiya aur workflow roka gaya.",
            ),
        )
        return self._cancel_all(state, persist, code="CONFIRMATION_DENIED")

    def pause(
        self,
        state: WorkflowState,
        principal: Principal,
        *,
        persist: Persist | None = None,
    ) -> WorkflowState:
        state = self._check(state, principal)
        # waiting_external bhi pause ho sakta hai: bahar gaya command
        # report ho to step sach dikhega, par workflow paused rahega
        # jab tak user resume na kare.
        if state.status not in {"pending", "waiting_confirmation", "waiting_external"}:
            raise WorkflowError("WORKFLOW_NOT_PAUSABLE")
        return self._transition(state, persist=persist, status="paused", pause_code="USER_PAUSED")

    def cancel(
        self,
        state: WorkflowState,
        principal: Principal,
        *,
        persist: Persist | None = None,
    ) -> WorkflowState:
        state = self._check(state, principal)
        if state.status in TERMINAL_WORKFLOW:
            raise WorkflowError("WORKFLOW_TERMINAL")
        return self._cancel_all(state, persist, code="USER_CANCELLED")


# ---- checkpoint dump/load (owner-scoped, version-checked) ---------------
SCHEMA_VERSION = 1


class WorkflowCheckpoint(Contract):
    schema_version: int = Field(default=SCHEMA_VERSION, ge=1, le=1)
    state: WorkflowState


def dump_workflow(state: WorkflowState, principal: Principal) -> bytes:
    try:
        state = WorkflowState.model_validate(state.model_dump(warnings=False))
        if state.principal != principal:
            raise WorkflowError("WORKFLOW_ACCESS_DENIED")
        payload = WorkflowCheckpoint(state=state).model_dump_json().encode()
    except WorkflowError:
        raise
    except Exception:
        raise WorkflowError("WORKFLOW_CHECKPOINT_INVALID") from None
    if len(payload) > MAX_CHECKPOINT_BYTES:
        raise WorkflowError("WORKFLOW_CHECKPOINT_TOO_LARGE")
    return payload


def load_workflow(
    payload: bytes,
    principal: Principal,
    *,
    workflow_id: str,
    expected_version: int,
) -> WorkflowState:
    if not isinstance(payload, bytes) or len(payload) > MAX_CHECKPOINT_BYTES:
        raise WorkflowError("WORKFLOW_CHECKPOINT_INVALID")
    try:
        data = json.loads(payload)
        if data.get("schema_version") != SCHEMA_VERSION:
            raise WorkflowError("WORKFLOW_CHECKPOINT_SCHEMA_UNSUPPORTED")
        state = WorkflowCheckpoint.model_validate(data).state
    except WorkflowError:
        raise
    except Exception:
        raise WorkflowError("WORKFLOW_CHECKPOINT_INVALID") from None
    if state.principal != principal:
        raise WorkflowError("WORKFLOW_ACCESS_DENIED")
    if state.workflow_id != workflow_id:
        raise WorkflowError("WORKFLOW_CHECKPOINT_MISMATCH")
    if state.version != expected_version:
        raise WorkflowError("WORKFLOW_VERSION_MISMATCH")
    return state


# ---- health / metrics -----------------------------------------------------
def workflow_metrics(states: list[WorkflowState]) -> dict:
    """Kitne workflow chale/poore/fail, kis haalat me atke hain."""
    by_status: dict[str, int] = {}
    step_by_status: dict[str, int] = {}
    stuck: dict[str, int] = {}
    for state in states:
        by_status[state.status] = by_status.get(state.status, 0) + 1
        if state.status in {
            "waiting_confirmation",
            "waiting_external",
            "paused",
            "running",
        }:
            key = state.pause_code or state.status
            stuck[key] = stuck.get(key, 0) + 1
        for step in state.steps:
            step_by_status[step.status] = step_by_status.get(step.status, 0) + 1
    total = len(states)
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
        "stuck_by_reason": stuck,
        "steps_by_status": step_by_status,
        "success_rate": (by_status.get("done", 0) / total) if total else None,
    }
