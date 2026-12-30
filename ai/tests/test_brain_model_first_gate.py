"""Model-first + clarification gate + guardrails + multi-turn proof.

Fake provider se siddh hota hai: asli model laga ho to wahi primary
samajhdar hai (deterministic parsers bypass nahi karte), uljhan par
action/proposal ki jagah sawaal jata hai, aur bina model ke label
imaandaar hai. Live Gemini/Ollama yahan NOT VERIFIED hai.
"""

import asyncio

import pytest

from shopping_ai.brain import (
    BrainIntent,
    BrainInterpreter,
    BrainSlots,
    apply_clarification_gate,
    rules_classify,
)
from shopping_ai.planner import BoundedPlanner


def run(coro):
    return asyncio.run(coro)


class FakeModel:
    name = "fake_model"

    def __init__(self, intent=None):
        self.intent = intent
        self.calls = 0
        self.seen = []

    async def understand(self, message, *, active_flow=None, history=()):
        self.calls += 1
        self.seen.append((message, active_flow, history))
        return self.intent


def intent(skill, name, **updates):
    updates.setdefault("confidence", 0.9)
    updates.setdefault("understood", "Samajh gaya.")
    return BrainIntent(skill=skill, intent=name, **updates)


# --- 1. Model-first: deterministic raaste bypass nahi karte ------------


@pytest.mark.parametrize(
    "message,model_intent",
    [
        # Referential screen command
        ("dusra wala kholo", intent("shopping", "open_offer", reference="ordinal", ordinal=2)),
        # Calendar/reminder
        (
            "kal subah 9 baje gym ki yaad dila do",
            intent(
                "reminder",
                "reminder_create",
                slots=BrainSlots(
                    reminder_title="gym", remind_at="2026-12-27T09:00:00+05:30", recurrence="none"
                ),
                dangerous_action="create_reminder",
                requires_confirmation=True,
            ),
        ),
        # Travel
        (
            "Delhi se Jaipur kal train dikhao",
            intent(
                "travel",
                "travel_search",
                slots=BrainSlots(
                    travel_mode="train",
                    origin="Delhi",
                    destination="Jaipur",
                    travel_date="2026-12-27",
                ),
                dangerous_action="create_travel_plan",
                requires_confirmation=True,
            ),
        ),
        # Form / review-trust (new feature)
        (
            "college form samjhao",
            intent("form", "form_help", slots=BrainSlots(form_kind="college")),
        ),
        ("reviews asli hain ya nakli", intent("shopping", "review_trust")),
        # Market literal + shoe intake
        ("delivery charge kitna lagega", intent("shopping", "market_costs")),
        (
            "nike ke kale shoes size 9 chahiye",
            intent(
                "shopping",
                "requirements",
                slots=BrainSlots(category="shoes", brand="nike", colour="black", size="9"),
            ),
        ),
        # Continuation jawab bhi model ka hai
        ("haan, ye wala", intent("shopping", "requirements", slots=BrainSlots(category="shoes"))),
    ],
)
def test_model_first_no_deterministic_bypass(message, model_intent):
    model = FakeModel(model_intent)
    result = run(
        BrainInterpreter(model).understand(
            message,
            active_flow="shopping",
            history=("user: mujhe shoes chahiye",),
        )
    )
    assert model.calls == 1, "model bypass ho gaya"
    assert result.source == "model"
    assert result.fallback_used is False
    assert result.intent.intent == model_intent.intent


def test_emergency_still_bypasses_model():
    model = FakeModel(intent("shopping", "requirements"))
    result = run(
        BrainInterpreter(model).understand(
            "seene me dard hai, saans nahi aa rahi", active_flow="shopping"
        )
    )
    assert model.calls == 0
    assert result.source == "emergency_rules"


def test_no_model_label_is_honest_everywhere():
    for message in (
        "kal subah 9 baje gym ki yaad dila do",
        "boss ko kuch likhna hai",
        "Delhi se Jaipur kal train dikhao",
    ):
        result = run(BrainInterpreter().understand(message))
        assert result.source in {"rules_only", "deterministic_route"}
        assert result.fallback_reason == "MODEL_NOT_CONFIGURED"
        assert "model laga nahi" in result.white_box.doing


# --- 2. Clarification gate: sawaal jeeta, proposal ruka ----------------


def test_low_confidence_dangerous_becomes_question_not_proposal():
    model = FakeModel(
        intent(
            "email",
            "email_send",
            confidence=0.4,
            slots=BrainSlots(recipient="boss"),
            dangerous_action="send_email",
            requires_confirmation=True,
            understood="Email bhej raha hoon boss ko.",
        )
    )
    result = run(BrainInterpreter(model).understand("boss ko mail bhej do"))
    assert result.source == "model"
    assert result.intent.clarification_question
    assert "sahi hai" in result.intent.clarification_question
    assert result.intent.dangerous_action is None
    assert result.intent.requires_confirmation is False
    # White-box me galat pakka daava nahi.
    assert "bhej raha" not in result.intent.understood
    plan = BoundedPlanner().propose(result.intent, goal="boss ko mail bhej do")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)
    assert any(step.kind == "ask" for step in plan.steps)


def test_alternatives_strip_but_pending_records_proposal():
    alt = intent(
        "shopping",
        "add_to_cart",
        slots=BrainSlots(category="shoes"),
        dangerous_action="add_to_cart",
        requires_confirmation=True,
        alternatives=("shoes", "sandals"),
    )
    assert alt.clarification_question
    assert alt.dangerous_action is None
    pending = intent(
        "shopping",
        "requirements",
        slots=BrainSlots(category="shoes"),
        dangerous_action="purchase",
        requires_confirmation=True,
        pending_tasks=({"skill": "reminder", "intent": "reminder_create", "text": "gym reminder"},),
    )
    # Pending queue proposal ko gayab nahi karti; confirmation ab bhi
    # lazmi hai aur planner dangerous step ko awaiting rakhta hai.
    assert pending.clarification_question is None
    assert pending.dangerous_action == "purchase"
    assert pending.requires_confirmation is True
    assert [task.intent for task in pending.pending_tasks] == ["reminder_create"]
    plan = BoundedPlanner().propose(pending, goal="shoes aur reminder")
    dangerous_steps = [step for step in plan.steps if step.kind == "dangerous_proposal"]
    assert dangerous_steps
    assert all(step.status == "awaiting_confirmation" for step in dangerous_steps)


def test_conditional_dangerous_is_null_and_planner_blocks():
    result = run(rules_classify("agar sasta mile to cart me daal do"))
    assert result.dangerous_action is None
    assert result.conditions
    assert result.clarification_question
    plan = BoundedPlanner().propose(result, goal="agar sasta mile to cart")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)
    model = FakeModel(
        intent(
            "shopping",
            "add_to_cart",
            slots=BrainSlots(category="shoes"),
            dangerous_action="add_to_cart",
            requires_confirmation=True,
            conditions=("sasta mile",),
        )
    )
    gated = run(BrainInterpreter(model).understand("agar sasta mile to shoes cart me daal do"))
    assert gated.intent.dangerous_action is None
    assert gated.intent.conditions
    plan = BoundedPlanner().propose(gated.intent, goal="agar sasta mile to shoes cart")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)


@pytest.mark.parametrize(
    "model_intent,message",
    [
        # Reminder: samay adhura
        (
            intent(
                "reminder",
                "reminder_create",
                slots=BrainSlots(reminder_title="gym"),
                dangerous_action="create_reminder",
                requires_confirmation=True,
            ),
            "gym ki yaad dila do",
        ),
        # Bill: due tareekh adhuri
        (
            intent(
                "bill",
                "bill_create",
                slots=BrainSlots(bill_name="bijli ka bill", bill_kind="bill"),
                dangerous_action="create_bill",
                requires_confirmation=True,
            ),
            "bijli ka bill add kar do",
        ),
        # Travel: route/tareekh adhura
        (
            intent(
                "travel",
                "travel_search",
                slots=BrainSlots(travel_mode="flight", budget_inr=5000),
                dangerous_action="create_travel_plan",
                requires_confirmation=True,
            ),
            "5000 ke andar flight dikhao",
        ),
        # Email: recipient adhura
        (
            intent(
                "email", "email_send", dangerous_action="send_email", requires_confirmation=True
            ),
            "mail bhej do",
        ),
        # Cart: cheez adhuri
        (
            intent(
                "shopping",
                "add_to_cart",
                dangerous_action="add_to_cart",
                requires_confirmation=True,
            ),
            "cart me daal do",
        ),
    ],
)
def test_incomplete_slots_record_proposal_but_do_not_execute(model_intent, message):
    result = run(BrainInterpreter(FakeModel(model_intent)).understand(message))
    # User ne kaam saaf bola hai: proposal record rehta hai.
    assert result.intent.dangerous_action == model_intent.dangerous_action
    assert result.intent.requires_confirmation is True
    plan = BoundedPlanner().propose(result.intent, goal=message)
    if result.intent.clarification_question:
        # Hard missing slot: sawaal pehle, dangerous step bilkul nahi.
        assert all(step.kind != "dangerous_proposal" for step in plan.steps)
        assert any(step.kind == "ask" for step in plan.steps)
    else:
        # Soft missing slot (reminder samay/bill due): proposal sirf
        # confirmation par rukta hai, execute nahi hota.
        dangerous_steps = [step for step in plan.steps if step.kind == "dangerous_proposal"]
        assert dangerous_steps
        assert all(step.status == "awaiting_confirmation" for step in dangerous_steps)


def test_complete_proposal_still_waits_for_confirmation():
    model = FakeModel(
        intent(
            "reminder",
            "reminder_create",
            slots=BrainSlots(
                reminder_title="gym", remind_at="2026-12-27T09:00:00+05:30", recurrence="none"
            ),
            dangerous_action="create_reminder",
            requires_confirmation=True,
        )
    )
    result = run(BrainInterpreter(model).understand("kal subah 9 baje gym ki yaad dila do"))
    assert result.intent.dangerous_action == "create_reminder"
    assert result.intent.clarification_question is None


def test_planner_negated_and_clarification_have_no_action_steps():
    negated = intent("shopping", "requirements", negated=True, slots=BrainSlots(category="shoes"))
    plan = BoundedPlanner().plan_for(negated, goal="shoes mat dikhao")
    assert all(
        step.kind not in {"search", "compare", "tool", "dangerous_proposal"} for step in plan.steps
    )
    clarify = intent(
        "shopping",
        "add_to_cart",
        slots=BrainSlots(category="shoes"),
        clarification_question="Kaunsa wala?",
    )
    plan = BoundedPlanner().plan_for(clarify, goal="cart")
    assert [step.kind for step in plan.steps] == ["understand", "ask", "verify"]


# --- 3. Model guardrails ------------------------------------------------


def test_model_schema_outside_output_rejected_to_labelled_fallback():
    model = FakeModel(
        {
            "skill": "shopping",
            "intent": "email_send",
            "dangerous_action": "send_email",
            "requires_confirmation": True,
            "confidence": 0.9,
            "understood": "bhej raha",
            "extra_field": 1,
        }
    )
    result = run(BrainInterpreter(model).understand("shoes dikhao"))
    assert result.source == "rules_fallback"
    assert result.fallback_reason == "MODEL_INVALID_OUTPUT"
    assert result.intent.skill == "shopping"


def test_model_negation_against_dangerous_rejected():
    model = FakeModel(
        intent(
            "email",
            "email_send",
            slots=BrainSlots(recipient="boss"),
            dangerous_action="send_email",
            requires_confirmation=True,
        )
    )
    result = run(BrainInterpreter(model).understand("boss ko mail mat bhejo"))
    assert result.source == "rules_fallback"
    assert result.fallback_reason == "MODEL_INVALID_OUTPUT"
    assert result.intent.dangerous_action is None


def test_model_negated_referential_action_rejected():
    model = FakeModel(intent("shopping", "open_offer", reference="ordinal", ordinal=1))
    result = run(BrainInterpreter(model).understand("pehla mat kholo"))
    assert result.source == "rules_fallback"
    assert result.intent.negated is True
    assert result.intent.actions == ()


def test_partial_negation_positive_clause_still_works():
    model = FakeModel(
        intent(
            "shopping",
            "add_to_cart",
            slots=BrainSlots(category="shoes"),
            dangerous_action="add_to_cart",
            requires_confirmation=True,
        )
    )
    result = run(BrainInterpreter(model).understand("order mat karo, shoes cart me daal do"))
    assert result.source == "model"
    assert result.intent.dangerous_action == "add_to_cart"


@pytest.mark.parametrize(
    "message,model_intent",
    [
        # Bill query par create_bill invent
        (
            "bijli ka bill kitna hai",
            intent(
                "bill",
                "bill_create",
                slots=BrainSlots(
                    bill_name="bijli ka bill", bill_kind="bill", due_date="2027-01-15"
                ),
                dangerous_action="create_bill",
                requires_confirmation=True,
            ),
        ),
        # Reminders list par create_reminder invent
        (
            "mere reminders batao",
            intent(
                "reminder",
                "reminder_create",
                slots=BrainSlots(reminder_title="gym", remind_at="2026-12-27T09:00:00+05:30"),
                dangerous_action="create_reminder",
                requires_confirmation=True,
            ),
        ),
        # Order tracking par purchase invent
        (
            "mera order kahan hai",
            intent(
                "shopping",
                "add_to_cart",
                slots=BrainSlots(category="shoes"),
                dangerous_action="purchase",
                requires_confirmation=True,
            ),
        ),
        # Bina bole email send invent
        (
            "boss ke baare me soch raha tha",
            intent(
                "email",
                "email_send",
                slots=BrainSlots(recipient="boss"),
                dangerous_action="send_email",
                requires_confirmation=True,
            ),
        ),
    ],
)
def test_dangerous_without_cue_becomes_question(message, model_intent):
    result = run(BrainInterpreter(FakeModel(model_intent)).understand(message))
    assert result.intent.dangerous_action is None
    assert result.intent.clarification_question


def test_history_cue_does_not_invent_new_dangerous():
    model = FakeModel(
        intent(
            "email",
            "email_send",
            slots=BrainSlots(recipient="boss"),
            dangerous_action="send_email",
            requires_confirmation=True,
        )
    )
    result = run(
        BrainInterpreter(model).understand(
            "aaj mausam kaisa hai",
            history=("user: boss ko mail bhej do",),
        )
    )
    assert result.intent.dangerous_action is None
    assert result.intent.clarification_question


def test_intent_slot_incoherence_asks_and_cleans_white_box():
    model = FakeModel(
        intent(
            "email",
            "email_send",
            slots=BrainSlots(
                recipient="boss",
                category="shoes",
                budget=2000,
                origin="Delhi",
                destination="Jaipur",
            ),
            dangerous_action="send_email",
            requires_confirmation=True,
            understood="Boss ko shoes wala mail bhej raha hoon.",
        )
    )
    result = run(BrainInterpreter(model).understand("boss ko mail bhej do"))
    assert result.intent.dangerous_action is None
    assert result.intent.clarification_question
    assert result.intent.slots.category is None
    assert result.intent.slots.origin is None
    assert "bhej raha" not in result.intent.understood


def test_dangerous_intent_mismatch_asks():
    model = FakeModel(
        intent(
            "email",
            "email_draft",
            slots=BrainSlots(recipient="boss"),
            dangerous_action="send_email",
            requires_confirmation=True,
        )
    )
    result = run(BrainInterpreter(model).understand("boss ko mail bhej do"))
    assert result.intent.dangerous_action is None
    assert result.intent.clarification_question
    # Convention: negated+dangerous schema par allowed hai (aadhi mana
    # aadhi haan me haan wala proposal); primary-mana ki suraksha
    # guardrail clause check se hoti hai, schema se nahi.
    partial = intent(
        "travel",
        "travel_search",
        negated=True,
        slots=BrainSlots(
            travel_mode="flight", origin="Delhi", destination="Patna", travel_date="2026-12-27"
        ),
        dangerous_action="create_travel_plan",
        requires_confirmation=True,
    )
    assert partial.negated is True
    assert partial.dangerous_action == "create_travel_plan"


def test_gate_function_directly_on_rules_intent():
    gated = apply_clarification_gate(
        intent(
            "travel",
            "travel_search",
            slots=BrainSlots(travel_mode="train", origin="Delhi"),
            dangerous_action="create_travel_plan",
            requires_confirmation=True,
        )
    )
    assert gated.dangerous_action == "create_travel_plan"
    assert gated.requires_confirmation is True
    assert gated.clarification_question
    plan = BoundedPlanner().propose(gated, goal="Delhi se train plan")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)


# --- 4. Multi-turn yaad --------------------------------------------------


def test_short_new_topic_wins_over_history():
    history = ("user: mujhe shoes chahiye 2000 tak",)
    email = run(rules_classify("email likh do", history=history))
    assert email.skill == "email"
    assert email.slots.category is None
    doctor = run(rules_classify("doctor dikhao", history=history))
    assert doctor.skill == "doctor"
    assert doctor.slots.category is None


def test_affirmation_continues_pending_queue_without_loop():
    history = ("user: shoes dikhao aur kal 9 baje gym reminder laga do",)
    result = run(rules_classify("haan", history=history))
    assert result.skill == "shopping"
    assert result.clarification_question is None
    assert [task.intent for task in result.pending_tasks] == ["reminder_create"]


def test_slot_answer_completes_prior_question():
    history = ("user: kal 9 baje gym ki yaad dila do", "assistant: 9 baje subah ya shaam?")
    result = run(rules_classify("subah wala", history=history))
    assert result.skill == "reminder"
    assert result.dangerous_action == "create_reminder"
    assert result.clarification_question is None
    assert result.slots.category is None


def test_correction_removes_slot_and_current_wins():
    history = ("user: shoes chahiye 2000 tak",)
    removed = run(rules_classify("budget hata do", history=history))
    assert removed.skill == "shopping"
    assert removed.slots.budget is None
    assert removed.slots.category == "shoes"
    colour = run(rules_classify("neela wala dikhao", history=history))
    assert colour.slots.colour == "blue"
    assert colour.clarification_question is None


def test_history_bounded_and_model_receives_it():
    model = FakeModel(intent("shopping", "requirements", slots=BrainSlots(category="shoes")))
    history = tuple(f"user: baat {index}" for index in range(30))
    result = run(
        BrainInterpreter(model).understand(
            "wahi wala dikhao", active_flow="shopping", history=history
        )
    )
    assert result.source == "model"
    assert len(model.seen[0][2]) == 12
