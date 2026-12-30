import asyncio

import pytest
from pydantic import ValidationError

from shopping_ai.brain import BrainIntent
from shopping_ai.planner import (
    BoundedPlanner,
    PlanProposal,
    PlanStep,
    StepOutcome,
    validate_plan_proposal,
)


def run(coro):
    return asyncio.run(coro)


def cart_intent():
    return BrainIntent(
        skill="shopping",
        intent="add_to_cart",
        dangerous_action="add_to_cart",
        requires_confirmation=True,
        understood="Cart me daalna hai.",
    )


def test_dangerous_step_never_executes_without_confirmation():
    planner = BoundedPlanner()
    plan = planner.plan_for(cart_intent(), goal="cart me daal do")
    executed = []

    async def executor(step):
        executed.append(step.step_id)
        return StepOutcome(verified=True, detail=f"{step.step_id} ho gaya")

    result = run(planner.execute(plan, executor, heard="cart me daal do"))
    assert result.status == "awaiting_confirmation"
    assert "dangerous" not in executed
    dangerous = [s for s in result.steps if s.step_id == "dangerous"][0]
    assert dangerous.status == "awaiting_confirmation"
    assert result.white_box[-1].failed


def test_confirmed_dangerous_step_executes_and_verifies():
    planner = BoundedPlanner()
    plan = planner.plan_for(cart_intent(), goal="cart me daal do")

    async def executor(step):
        return StepOutcome(verified=True, detail=f"{step.step_id} verified")

    result = run(planner.execute(plan, executor, confirmed_step_ids=frozenset({"dangerous"})))
    assert result.status == "done"
    assert all(s.status == "done" for s in result.steps)
    assert len(result.white_box) == len(result.steps)
    assert all(record.done for record in result.white_box)


def test_verification_failure_retries_bounded_then_fails_plan():
    planner = BoundedPlanner(max_retries_per_step=2)
    plan = planner.plan_for(
        BrainIntent(skill="shopping", intent="requirements", understood="shoes"),
        goal="shoes chahiye",
    )
    calls = {"search": 0}

    async def executor(step):
        if step.step_id == "search":
            calls["search"] += 1
            return StepOutcome(verified=False, detail="koi offer verify nahi hua")
        return StepOutcome(verified=True, detail="ok")

    result = run(planner.execute(plan, executor))
    assert result.status == "failed"
    assert calls["search"] == 3  # 1 + 2 bounded retries
    statuses = {s.step_id: s.status for s in result.steps}
    assert statuses["search"] == "failed"
    assert statuses["verify_result"] == "skipped"
    assert "verify nahi hua" in result.white_box[-1].failed


def test_emergency_plan_is_single_help_step():
    planner = BoundedPlanner()
    plan = planner.plan_for(
        BrainIntent(skill="emergency", intent="emergency", understood="emergency"),
        goal="madad",
    )
    assert len(plan.steps) == 1
    assert plan.steps[0].dangerous_action is None


def test_model_plan_proposal_is_bounded_and_dangerous_gated():
    steps = tuple(
        PlanStep(
            step_id=f"s{i}",
            title=f"step {i}",
            kind="search",
            verification="check",
        )
        for i in range(9)
    )
    with pytest.raises(ValueError, match="limit is 8"):
        validate_plan_proposal(PlanProposal(goal="goal", steps=steps), skill="shopping")
    with pytest.raises(ValidationError):
        PlanStep(
            step_id="buy",
            title="kharido",
            kind="search",
            verification="check",
            dangerous_action="purchase",
            requires_confirmation=True,
        )


def test_propose_marks_dangerous_awaiting_confirmation_without_executing():
    planner = BoundedPlanner()
    plan = planner.propose(cart_intent(), goal="ye wala cart me daal do")
    assert plan.status == "awaiting_confirmation"
    dangerous = [s for s in plan.steps if s.kind == "dangerous_proposal"]
    assert len(dangerous) == 1
    assert dangerous[0].status == "awaiting_confirmation"
    assert dangerous[0].attempts == 0
    assert all(s.status in ("pending", "awaiting_confirmation") for s in plan.steps)
    assert plan.white_box[0].heard == "ye wala cart me daal do"
    assert plan.white_box[0].failed  # confirmation nahi mila, saaf likha hai


def test_propose_safe_goal_is_ready_with_white_box():
    planner = BoundedPlanner()
    plan = planner.propose(
        BrainIntent(skill="shopping", intent="requirements", understood="shoes"),
        goal="saste shoes chahiye",
    )
    assert plan.status == "ready"
    assert plan.goal == "saste shoes chahiye"
    assert plan.white_box[0].done
    assert plan.white_box[0].failed is None


def test_brain_routing_goal_to_plan_end_to_end():
    """Brain (fake model) -> intent -> planner proposal, dangerous gated."""
    from shopping_ai.brain import BrainInterpreter

    class FakeModel:
        name = "fake_model"

        async def understand(self, message, *, active_flow=None):
            return cart_intent()

    async def scenario():
        brain = BrainInterpreter(FakeModel(), max_attempts=2, timeout_seconds=5)
        result = await brain.understand("ye wala cart me daal do")
        assert result.source == "model"
        plan = BoundedPlanner().propose(result.intent, goal="ye wala cart me daal do")
        assert plan.skill == "shopping"
        assert plan.status == "awaiting_confirmation"
        executed = []

        async def executor(step):
            executed.append(step.step_id)
            return StepOutcome(verified=True, detail="ok")

        outcome = await BoundedPlanner().execute(plan, executor)
        assert outcome.status == "awaiting_confirmation"
        assert "dangerous" not in executed

    run(scenario())


def test_step_retry_then_success_verifies():
    planner = BoundedPlanner(max_retries_per_step=2)
    plan = planner.plan_for(
        BrainIntent(skill="shopping", intent="requirements", understood="shoes"),
        goal="shoes chahiye",
    )
    attempts = {"search": 0}

    async def executor(step):
        if step.step_id == "search":
            attempts["search"] += 1
            if attempts["search"] < 3:
                raise RuntimeError("store timeout")
        return StepOutcome(verified=True, detail=f"{step.step_id} verified")

    result = run(planner.execute(plan, executor))
    assert result.status == "done"
    search = [s for s in result.steps if s.step_id == "search"][0]
    assert search.attempts == 3 and search.status == "done"
    assert len(result.white_box) == len(result.steps)


def test_executor_cancellation_propagates_not_swallowed():
    planner = BoundedPlanner()
    plan = planner.plan_for(
        BrainIntent(skill="shopping", intent="requirements", understood="shoes"),
        goal="shoes chahiye",
    )

    async def executor(step):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        run(planner.execute(plan, executor))


def test_waiting_external_outcome_never_verified_and_no_retry():
    # waiting + verified ek saath schema par hi rukta hai: report aaya
    # hi nahi to verified ka daava jhooth hoga.
    with pytest.raises(ValidationError):
        StepOutcome(verified=True, detail="ho gaya", waiting_external=True)

    planner = BoundedPlanner(max_retries_per_step=3)
    plan = planner.plan_for(
        BrainIntent(skill="shopping", intent="requirements", understood="shoes"),
        goal="shoes chahiye",
    )
    calls = []

    async def executor(step):
        calls.append(step.step_id)
        if step.step_id == "search":
            return StepOutcome(
                verified=False,
                detail="Command frontend ko gaya, report baaki hai.",
                waiting_external=True,
            )
        return StepOutcome(verified=True, detail=f"{step.step_id} ho gaya")

    result = run(planner.execute(plan, executor))
    assert result.status == "waiting_external"
    search = [s for s in result.steps if s.step_id == "search"][0]
    assert search.status == "waiting_external"  # done bilkul nahi
    assert search.attempts == 1  # retry nahi, duplicate command nahi
    assert calls.count("search") == 1
    # Baaki steps skipped nahi, pending hain — report ke baad chalenge.
    later = [s for s in result.steps if s.step_id not in ("understand", "search")]
    assert later and all(s.status == "pending" for s in later)
    record = result.white_box[-1]
    assert record.done is None and record.failed is None
    assert "intezaar" in record.doing
