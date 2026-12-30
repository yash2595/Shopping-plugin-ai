"""Orchestration proof: state machine, retry/timeout, checkpoint resume,
cancel/pause/resume, confirmation gate, parallel+dependent kram, metrics."""

import asyncio

import pytest
from pydantic import ValidationError

from shopping_ai.brain import BrainIntent
from shopping_ai.orchestrator import Principal
from shopping_ai.planner import StepOutcome
from shopping_ai.workflow import (
    WorkflowError,
    WorkflowOrchestrator,
    WorkflowStep,
    dump_workflow,
    load_workflow,
    workflow_metrics,
)

OWNER = Principal(owner_id="user_1", session_id="sess_1")
OTHER = Principal(owner_id="user_2", session_id="sess_2")


def run(coro):
    return asyncio.run(coro)


def step(step_id, *, deps=(), dangerous=None, retries=0, timeout=5.0):
    return WorkflowStep(
        step_id=step_id,
        title=f"Step {step_id}",
        kind="dangerous_proposal" if dangerous else "propose",
        tool=dangerous or "propose_answer",
        verification="verify ho",
        depends_on=deps,
        dangerous_action=dangerous,
        requires_confirmation=dangerous is not None,
        max_retries=retries,
        timeout_seconds=timeout,
    )


def custom(orch, steps):
    return orch.create_custom(
        OWNER,
        skill="shopping",
        intent_name="requirements",
        goal="goal",
        heard="goal karo",
        understood="Samajh gaya.",
        steps=tuple(steps),
    )


def ok_executor(log):
    async def executor(s):
        log.append(s.step_id)
        return StepOutcome(verified=True, detail=f"{s.step_id} ho gaya")

    return executor


def test_brain_route_selects_skill_and_tools():
    orch = WorkflowOrchestrator()
    intent = BrainIntent(
        skill="shopping",
        intent="add_to_cart",
        dangerous_action="add_to_cart",
        requires_confirmation=True,
        understood="Cart me daalna hai.",
    )
    state = orch.create_from_intent(OWNER, intent, goal="cart me daal do", heard="cart me daal do")
    assert state.skill == "shopping"
    tools = {s.step_id: s.tool for s in state.steps}
    assert tools["search"] == "market_search"
    assert tools["compare"] == "compare_offers"
    assert tools["dangerous"] == "add_to_cart"
    # Planner kram dependency ban gaya: har step pichhle ke baad hi.
    assert state.steps[1].depends_on == (state.steps[0].step_id,)


def test_fail_then_retry_succeeds():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a", retries=2)])
    calls = {"n": 0}

    async def flaky(s):
        calls["n"] += 1
        if calls["n"] < 3:
            return StepOutcome(verified=False, detail="abhi nahi")
        return StepOutcome(verified=True, detail="ho gaya")

    result = run(orch.run(state, OWNER, flaky))
    assert result.status == "done"
    assert result.steps[0].attempts == 3
    assert result.records[-1].white_box.done == "ho gaya"


def test_retry_exhausted_fails_and_dependents_cancelled():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a", retries=1), step("b", deps=("a",))])

    async def always_fail(s):
        return StepOutcome(verified=False, detail="nahi hua")

    result = run(orch.run(state, OWNER, always_fail))
    assert result.status == "failed"
    statuses = {s.step_id: s.status for s in result.steps}
    assert statuses == {"a": "failed", "b": "cancelled"}
    assert result.steps[0].attempts == 2  # 1 + 1 bounded retry
    assert result.records[-1].white_box.failed


def test_step_timeout_is_bounded_and_recorded():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("slow", retries=1, timeout=0.05)])

    async def slow(s):
        await asyncio.sleep(5)
        return StepOutcome(verified=True, detail="der se")

    result = run(orch.run(state, OWNER, slow))
    assert result.status == "failed"
    assert result.steps[0].error_code == "STEP_TIMEOUT"
    assert result.steps[0].attempts == 2
    assert "timeout" in result.steps[0].detail


def test_checkpoint_resume_new_instance_skips_done_steps():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a"), step("b", deps=("a",)), step("c", deps=("b",))])
    checkpoints = []
    signal = {"pause": False}

    def control():
        return "pause" if signal["pause"] else None

    async def executor(s):
        if s.step_id == "a":
            signal["pause"] = True
        return StepOutcome(verified=True, detail=f"{s.step_id} done")

    paused = run(orch.run(state, OWNER, executor, persist=checkpoints.append, control=control))
    assert paused.status == "paused"
    assert {s.step_id: s.status for s in paused.steps}["a"] == "done"
    # Restart: checkpoint bytes se naya instance, purani state.
    payload = dump_workflow(checkpoints[-1], OWNER)
    restored = load_workflow(
        payload, OWNER, workflow_id=state.workflow_id, expected_version=paused.version
    )
    log = []
    fresh = WorkflowOrchestrator()
    result = run(fresh.run(restored, OWNER, ok_executor(log)))
    assert result.status == "done"
    assert log == ["b", "c"]  # done step dobara nahi chala


def test_crash_running_step_recovers_on_resume():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a"), step("b", deps=("a",))])
    crashed = state.model_copy(
        update={
            "status": "running",
            "steps": (
                state.steps[0].model_copy(update={"status": "running", "attempts": 1}),
                state.steps[1],
            ),
        }
    )
    log = []
    result = run(orch.run(crashed, OWNER, ok_executor(log)))
    assert result.status == "done"
    assert log == ["a", "b"]


def test_cancel_mid_run_via_control():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a"), step("b", deps=("a",))])
    signal = {"cancel": False}

    async def executor(s):
        signal["cancel"] = True
        return StepOutcome(verified=True, detail="a done")

    result = run(
        orch.run(
            state,
            OWNER,
            executor,
            control=lambda: "cancel" if signal["cancel"] else None,
        )
    )
    assert result.status == "cancelled"
    assert {s.step_id: s.status for s in result.steps} == {
        "a": "done",
        "b": "cancelled",
    }


def test_task_cancellation_persists_cancelled_checkpoint():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a", timeout=30)])
    checkpoints = []

    async def scenario():
        async def slow(s):
            await asyncio.sleep(30)
            return StepOutcome(verified=True, detail="x")

        task = asyncio.create_task(orch.run(state, OWNER, slow, persist=checkpoints.append))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(scenario())
    assert checkpoints[-1].status == "cancelled"
    assert checkpoints[-1].pause_code == "RUN_INTERRUPTED"


def test_pause_then_resume_and_cancel_api():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a")])
    paused = orch.pause(state, OWNER)
    assert paused.status == "paused"
    log = []
    result = run(orch.run(paused, OWNER, ok_executor(log)))
    assert result.status == "done" and log == ["a"]
    with pytest.raises(WorkflowError):
        orch.cancel(result, OWNER)  # terminal cancel nahi hota


def test_confirmation_gate_yes_executes_no_cancels_safely():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("prep"), step("buy", deps=("prep",), dangerous="purchase")])
    log = []
    waiting = run(orch.run(state, OWNER, ok_executor(log)))
    assert waiting.status == "waiting_confirmation"
    assert log == ["prep"]  # bina haan dangerous executor ko gaya hi nahi
    assert waiting.step("buy").status == "waiting_confirmation"
    assert waiting.records[-1].white_box.failed

    approved = orch.confirm(waiting, OWNER, step_id="buy", approved=True)
    result = run(orch.run(approved, OWNER, ok_executor(log)))
    assert result.status == "done"
    assert log == ["prep", "buy"]

    # Na wala raasta: executor kabhi nahi, workflow surakshit cancelled.
    log2 = []
    waiting2 = run(orch.run(state, OWNER, ok_executor(log2)))
    denied = orch.confirm(waiting2, OWNER, step_id="buy", approved=False)
    assert denied.status == "cancelled"
    assert denied.pause_code == "CONFIRMATION_DENIED"
    assert log2 == ["prep"]


def test_delete_step_also_gated():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("del", dangerous="delete")])
    log = []
    waiting = run(orch.run(state, OWNER, ok_executor(log)))
    assert waiting.status == "waiting_confirmation"
    assert log == []


def test_parallel_independent_dependent_order_and_limit():
    orch = WorkflowOrchestrator(max_parallel=2)
    state = custom(
        orch,
        [
            step("a"),
            step("b"),
            step("c"),
            step("d", deps=("a", "b", "c")),
        ],
    )
    active = {"now": 0, "peak": 0}
    order = []

    async def executor(s):
        active["now"] += 1
        active["peak"] = max(active["now"], active["peak"])
        await asyncio.sleep(0.02)
        order.append(s.step_id)
        active["now"] -= 1
        return StepOutcome(verified=True, detail="ok")

    result = run(orch.run(state, OWNER, executor))
    assert result.status == "done"
    assert active["peak"] == 2  # parallel seema 2, usse zyada nahi
    assert order[-1] == "d"  # dependent sabke baad


def test_cross_user_access_denied_and_checkpoint_owner_check():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("a")])
    with pytest.raises(WorkflowError):
        run(orch.run(state, OTHER, ok_executor([])))
    with pytest.raises(WorkflowError):
        orch.cancel(state, OTHER)
    payload = dump_workflow(state, OWNER)
    with pytest.raises(WorkflowError):
        load_workflow(payload, OTHER, workflow_id=state.workflow_id, expected_version=0)
    with pytest.raises(WorkflowError):
        load_workflow(payload, OWNER, workflow_id=state.workflow_id, expected_version=9)


def test_dag_validation_cycle_and_unknown_dependency():
    orch = WorkflowOrchestrator()
    with pytest.raises(ValidationError):
        custom(orch, [step("a", deps=("b",)), step("b", deps=("a",))])
    with pytest.raises(ValidationError):
        custom(orch, [step("a", deps=("ghost",))])
    with pytest.raises(ValidationError):
        WorkflowStep(
            step_id="x",
            title="x",
            kind="dangerous_proposal",
            tool="purchase",
            verification="v",
            dangerous_action="purchase",
            requires_confirmation=False,
        )


def test_metrics_counts_and_stuck_reasons():
    orch = WorkflowOrchestrator()
    done = run(orch.run(custom(orch, [step("a")]), OWNER, ok_executor([])))
    waiting = run(
        orch.run(custom(orch, [step("buy", dangerous="purchase")]), OWNER, ok_executor([]))
    )
    paused = orch.pause(custom(orch, [step("a")]), OWNER)
    metrics = workflow_metrics([done, waiting, paused])
    assert metrics["total"] == 3
    assert metrics["done"] == 1 and metrics["active"] == 2
    assert metrics["stuck_by_reason"]["CONFIRMATION_REQUIRED"] == 1
    assert metrics["stuck_by_reason"]["USER_PAUSED"] == 1
    assert metrics["steps_by_status"]["waiting_confirmation"] == 1


# -- waiting_external: command gaya, report baaki, done ka jhooth nahi --


def waiting_executor(log, waiting_ids):
    async def executor(s):
        log.append(s.step_id)
        if s.step_id in waiting_ids:
            return StepOutcome(
                verified=False,
                detail=f"{s.step_id} command bahar gaya, report baaki hai",
                waiting_external=True,
            )
        return StepOutcome(verified=True, detail=f"{s.step_id} ho gaya")

    return executor


def test_waiting_external_step_not_done_dependents_do_not_run():
    orch = WorkflowOrchestrator()
    state = custom(
        orch,
        [
            step("open", retries=3),
            step("scroll", deps=("open",)),
            step("analyze", deps=("scroll",)),
        ],
    )
    log = []
    result = run(orch.run(state, OWNER, waiting_executor(log, {"open"})))
    # Command bante hi step done NAHI: waiting_external, workflow bhi
    # wahi, pause_code FRONTEND_REPORT_WAIT. Retry bhi nahi hua
    # (retries=3 ke bawjud ek hi koshish), dependents chale hi nahi.
    assert result.status == "waiting_external"
    assert result.pause_code == "FRONTEND_REPORT_WAIT"
    assert result.step("open").status == "waiting_external"
    assert result.step("open").attempts == 1
    assert result.step("scroll").status == "pending"
    assert result.step("analyze").status == "pending"
    assert log == ["open"]
    record = [r for r in result.records if r.step_id == "open"][-1]
    assert record.status == "waiting_external"
    assert record.white_box.done is None
    assert record.white_box.failed is None
    assert "intezaar" in record.white_box.doing

    # Dobara run/resume: waiting step retry nahi, version bhi nahi
    # badhta, executor bulaya hi nahi jata.
    log.clear()
    again = run(orch.run(result, OWNER, waiting_executor(log, {"open"})))
    assert again.status == "waiting_external"
    assert again.version == result.version
    assert log == []


def test_resolve_external_success_done_dependent_can_run():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("open"), step("scroll", deps=("open",))])
    waiting = run(orch.run(state, OWNER, waiting_executor([], {"open"})))
    persisted = []
    resolved = orch.resolve_external(
        waiting,
        OWNER,
        step_id="open",
        success=True,
        detail="Offer page khul gaya (report mila).",
        persist=persisted.append,
    )
    assert resolved.step("open").status == "done"
    assert resolved.status == "pending"  # scroll ab chal sakta hai
    assert resolved.pause_code is None
    assert resolved.version == waiting.version + 1
    assert persisted and persisted[-1].version == resolved.version
    record = resolved.records[-1]
    assert record.step_id == "open" and record.status == "done"
    assert record.white_box.done == "Offer page khul gaya (report mila)."

    log = []
    done = run(orch.run(resolved, OWNER, ok_executor(log)))
    assert done.status == "done"
    assert log == ["scroll"]  # open dobara nahi chala


def test_resolve_external_fail_and_expired_dependents_cancelled():
    orch = WorkflowOrchestrator()
    for error_code in ("FRONTEND_REPORT_FAILED", "PENDING_ACTION_EXPIRED"):
        state = custom(
            orch,
            [
                step("capture"),
                step("analyze", deps=("capture",)),
                step("verdict", deps=("analyze",)),
            ],
        )
        waiting = run(orch.run(state, OWNER, waiting_executor([], {"capture"})))
        resolved = orch.resolve_external(
            waiting,
            OWNER,
            step_id="capture",
            success=False,
            detail="Report fail/expire ho gaya.",
            error_code=error_code,
        )
        assert resolved.step("capture").status == "failed"
        assert resolved.step("capture").error_code == error_code
        assert resolved.step("analyze").status == "cancelled"
        assert resolved.step("verdict").status == "cancelled"
        assert resolved.status == "failed"
        assert resolved.records[-1].white_box.failed == "Report fail/expire ho gaya."


def test_waiting_external_pause_cancel_and_metrics_active():
    orch = WorkflowOrchestrator()
    state = custom(orch, [step("open"), step("scroll", deps=("open",))])
    waiting = run(orch.run(state, OWNER, waiting_executor([], {"open"})))

    metrics = workflow_metrics([waiting])
    assert metrics["active"] == 1  # waiting_external active me gina
    assert metrics["by_status"]["waiting_external"] == 1
    assert metrics["stuck_by_reason"]["FRONTEND_REPORT_WAIT"] == 1
    assert metrics["steps_by_status"]["waiting_external"] == 1

    # Pause: report aane par step sach dikhega par workflow paused
    # rahega jab tak resume na ho; resume par dependent chalta hai.
    paused = orch.pause(waiting, OWNER)
    assert paused.status == "paused"
    resolved = orch.resolve_external(
        paused, OWNER, step_id="open", success=True, detail="Khul gaya."
    )
    assert resolved.step("open").status == "done"
    assert resolved.status == "paused"
    log = []
    done = run(orch.run(resolved, OWNER, ok_executor(log)))
    assert done.status == "done" and log == ["scroll"]

    # Cancel: waiting step samet sab cancelled.
    cancelled = orch.cancel(waiting, OWNER)
    assert cancelled.status == "cancelled"
    assert cancelled.step("open").status == "cancelled"
    assert cancelled.step("scroll").status == "cancelled"


def test_waiting_external_independent_steps_continue_and_checkpoint():
    orch = WorkflowOrchestrator()
    state = custom(
        orch,
        [step("open"), step("compare"), step("scroll", deps=("open",))],
    )
    log = []
    result = run(orch.run(state, OWNER, waiting_executor(log, {"open"})))
    # Independent compare chala, dependent scroll nahi.
    assert result.step("compare").status == "done"
    assert result.step("open").status == "waiting_external"
    assert result.step("scroll").status == "pending"
    assert result.status == "waiting_external"
    assert set(log) == {"open", "compare"}

    # Checkpoint round-trip waiting haalat ke saath.
    loaded = load_workflow(
        dump_workflow(result, OWNER),
        OWNER,
        workflow_id=result.workflow_id,
        expected_version=result.version,
    )
    assert loaded.status == "waiting_external"
    assert loaded.step("open").status == "waiting_external"

    # Dusra user resolve nahi kar sakta; galat step par saaf error.
    with pytest.raises(WorkflowError, match="WORKFLOW_ACCESS_DENIED"):
        orch.resolve_external(result, OTHER, step_id="open", success=True, detail="x")
    with pytest.raises(WorkflowError, match="STEP_NOT_WAITING_EXTERNAL"):
        orch.resolve_external(result, OWNER, step_id="scroll", success=True, detail="x")


def test_referential_plan_steps_keep_real_tool_names():
    orch = WorkflowOrchestrator()
    intent = BrainIntent(
        skill="shopping",
        intent="scroll_to_reviews",
        actions=[
            {"tool": "open_offer", "reference": "ordinal", "ordinal": 2},
            {"tool": "scroll_to_reviews", "reference": "ordinal", "ordinal": 2},
        ],
        understood="Dusra kholo, reviews tak jao.",
    )
    state = orch.create_from_intent(
        OWNER, intent, goal="dusra kholo reviews", heard="dusra kholo reviews"
    )
    tools = [s.tool for s in state.steps]
    # Browser steps propose_answer bankar fake-done nahi honge: asal
    # tool naam hai, handler waiting_external/imaandaar fail dega.
    assert "open_offer" in tools
    assert "scroll_to_reviews" in tools
