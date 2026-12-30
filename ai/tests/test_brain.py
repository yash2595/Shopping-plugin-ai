import asyncio

import pytest
from pydantic import ValidationError

from shopping_ai.brain import (
    AdmissionDenied,
    BrainIntent,
    BrainInterpreter,
    rules_classify,
)
from shopping_ai.planner import BoundedPlanner
from shopping_ai.providers.base import ProviderError


def run(coro):
    return asyncio.run(coro)


class FakeModel:
    name = "fake_model"

    def __init__(self, intent=None, error=None):
        self.intent = intent
        self.error = error
        self.calls = 0

    async def understand(self, message, *, active_flow=None):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.intent


def test_emergency_beats_active_flow_and_model_is_not_called():
    model = FakeModel(error=AssertionError("model must not be called"))
    brain = BrainInterpreter(model)
    result = run(brain.understand("seene me dard hai, saans nahi aa rahi", active_flow="shopping"))
    assert result.intent.skill == "emergency"
    assert result.source == "emergency_rules"
    assert result.fallback_used is False
    assert model.calls == 0


def test_emergency_negation_without_symptom_is_not_emergency():
    result = run(BrainInterpreter().understand("koi emergency nahi hai, shoes dikhao"))
    assert result.intent.skill == "shopping"


def test_model_is_primary_and_result_says_so():
    intent = BrainIntent(
        skill="email",
        intent="email_draft",
        confidence=0.9,
        understood="Samajh gaya, email draft chahiye.",
    )
    brain = BrainInterpreter(FakeModel(intent=intent))
    result = run(brain.understand("boss ko kuch likhna hai"))
    assert result.source == "model"
    assert result.fallback_used is False
    assert result.attempts == 1
    assert result.white_box.understood


def test_model_failure_falls_back_to_rules_with_flag_and_reason():
    brain = BrainInterpreter(FakeModel(error=ProviderError("MODEL_API_ERROR")))
    result = run(brain.understand("boss ko email likho"))
    assert result.source == "rules_fallback"
    assert result.fallback_used is True
    assert result.fallback_reason == "MODEL_API_ERROR"
    assert result.intent.skill == "email"
    assert result.white_box.failed


def test_retryable_error_retries_bounded_then_fallback():
    model = FakeModel(error=ProviderError("MODEL_RATE_LIMIT", retryable=True))
    brain = BrainInterpreter(model, max_attempts=2)
    result = run(brain.understand("earbuds chahiye"))
    assert model.calls == 2
    assert result.attempts == 2
    assert result.fallback_used is True
    assert result.fallback_reason == "MODEL_RATE_LIMIT"


def test_invalid_model_output_falls_back_without_retry():
    model = FakeModel(intent={"skill": "shopping", "intent": "email_draft"})
    brain = BrainInterpreter(model, max_attempts=3)
    result = run(brain.understand("earbuds chahiye"))
    assert model.calls == 1
    assert result.fallback_reason == "MODEL_INVALID_OUTPUT"


def test_model_timeout_falls_back_flagged():
    class Slow:
        name = "slow"

        async def understand(self, message, *, active_flow=None):
            await asyncio.sleep(5)

    brain = BrainInterpreter(Slow(), max_attempts=1, timeout_seconds=0.05)
    result = run(brain.understand("earbuds chahiye"))
    assert result.fallback_used is True
    assert result.fallback_reason == "MODEL_TIMEOUT"


def test_admission_denied_never_calls_model_and_flags_fallback():
    model = FakeModel(error=AssertionError("model must not be called"))

    async def deny():
        raise AdmissionDenied("BRAIN_DAILY_CAP_REACHED")

    brain = BrainInterpreter(model, admission=deny)
    result = run(brain.understand("earbuds chahiye"))
    assert model.calls == 0
    assert result.fallback_used is True
    assert result.fallback_reason == "BRAIN_DAILY_CAP_REACHED"


def test_rules_only_demo_is_labelled_not_model():
    result = run(BrainInterpreter().understand("doctor ko dikhana hai"))
    assert result.source == "rules_only"
    assert result.provider == "rules_only_demo"
    assert result.intent.skill == "doctor"


def test_memory_context_goes_to_model_and_memory_used_is_honest():
    seen = {}

    class MemoryModel:
        name = "fake_model"

        async def understand(self, message, *, active_flow=None, memory_context=None):
            seen["memory_context"] = memory_context
            return BrainIntent(
                skill="shopping",
                intent="requirements",
                confidence=0.9,
                understood="Samajh gaya, shopping ka kaam hai.",
            )

    context = "User ki yaad: neela rang pasand hai"
    result = run(
        BrainInterpreter(MemoryModel()).understand(
            "dost ke liye kuch lena hai", memory_context=context
        )
    )
    assert result.source == "model"
    assert result.memory_used is True
    assert seen["memory_context"] == context

    # Rules-only / emergency jawab me yaad istemal ka daava nahi hota.
    rules = run(BrainInterpreter().understand("doctor ko dikhana hai", memory_context=context))
    assert rules.source == "rules_only"
    assert rules.memory_used is False
    emergency = run(
        BrainInterpreter(MemoryModel()).understand(
            "seene me dard hai, saans nahi aa rahi", memory_context=context
        )
    )
    assert emergency.source == "emergency_rules"
    assert emergency.memory_used is False


def test_dangerous_action_is_proposal_only_schema():
    with pytest.raises(ValidationError):
        BrainIntent(
            skill="shopping",
            intent="add_to_cart",
            dangerous_action="add_to_cart",
            requires_confirmation=False,
            understood="cart",
        )
    # Convention: negated+dangerous partial negation me allowed hai
    # (mana hissa + haan wala proposal); bina confirmation ab bhi nahi.
    partial = BrainIntent(
        skill="shopping",
        intent="add_to_cart",
        dangerous_action="add_to_cart",
        requires_confirmation=True,
        negated=True,
        understood="order mat karo, cart me daal do",
    )
    assert partial.negated is True


def test_rules_correction_negation_and_slots():
    correction = run(rules_classify("arre nahi, kala nahi neela chahiye"))
    assert correction.correction is True
    negated = run(rules_classify("cart me mat daalna"))
    assert negated.negated is True and negated.dangerous_action is None
    gift = run(rules_classify("mummy ke liye gift 2000 tak"))
    assert gift.slots.recipient == "mother"  # canonical (slot sheet)
    assert str(gift.slots.budget) == "2000"
    send = run(rules_classify("sir ko mail bhej do"))
    assert send.dangerous_action == "send_email"
    assert send.requires_confirmation is True


def test_conversation_emergency_first_even_mid_email_flow(now):
    from shopping_ai import Conversation, ConversationTurn, Orchestrator, Principal, ShoppingAI
    from shopping_ai.providers.mock import MockProvider

    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)),
        interpreter=BrainInterpreter(),
    )
    principal = Principal(owner_id="u1", session_id="s1")
    state = conversation.start(principal).state
    reply = run(
        conversation.respond(
            state,
            principal,
            ConversationTurn(request_id="t1", message="boss ko email likho"),
            expected_version=state.version,
        )
    )
    assert "email" in reply.message.casefold()
    assert "bheja nahi" in reply.message
    reply2 = run(
        conversation.respond(
            reply.state,
            principal,
            ConversationTurn(
                request_id="t2",
                message="email chhodo, seene me dard hai saans nahi aa rahi",
            ),
            expected_version=reply.state.version,
        )
    )
    assert "112" in reply2.message
    assert reply2.status == "chat"


def test_interpret_adapter_maps_skills_to_meaning():
    brain = BrainInterpreter()
    assert run(brain.interpret("boss ko email likho", None)).intent == "email"
    assert run(brain.interpret("doctor ko dikhana hai", None)).intent == "doctor"
    assert run(brain.interpret("aaj mausam kaisa hai", None)).intent == "general_question"
    assert run(brain.interpret("ambulance bulao behosh ho gaya", None)).intent == "emergency"


def test_brain_rules_keep_open_offer_ordinal():
    import asyncio

    from shopping_ai.brain import BrainInterpreter

    meaning = asyncio.run(BrainInterpreter().interpret("open first offer", None))
    assert meaning.intent == "open_offer"
    assert meaning.reference == "ordinal"
    assert meaning.ordinal == 1


def test_rules_paraphrase_routes_without_keyword():
    # Category/skill shabd bole bina matlab pakadna.
    formal = run(
        rules_classify("kal office me presentation hai, uske liye kuch formal pehenna hai")
    )
    assert formal.intent == "requirements" and formal.slots.category == "clothing"
    screen = run(rules_classify("mummy ko video call karna hai, bade screen wala kuch chahiye"))
    assert screen.slots.category == "phone" and screen.slots.recipient is None
    send = run(rules_classify("likh diya hai, bas bhej dena hai boss ko"))
    assert send.intent == "email_send" and send.dangerous_action == "send_email"
    assert send.requires_confirmation is True
    symptom = run(rules_classify("ghutne me sujan hai, chalna mushkil ho raha hai"))
    assert symptom.skill == "doctor" and symptom.intent == "doctor_advice"
    previous = run(
        rules_classify(
            "wo wala jo kal dikhaya tha, usi ka bada version chahiye", active_flow="shopping"
        )
    )
    assert previous.correction is True and previous.reference == "previous"
    report = run(rules_classify("sir ne bola hai report kal tak pahunch jani chahiye"))
    assert report.intent == "email_draft" and report.dangerous_action is None


def test_rules_paraphrase_negative_controls():
    # Milta-julta shabd har baar wahi skill nahi hota.
    parcel = run(rules_classify("parcel bhej dena hai dost ko kal"))
    assert parcel.skill != "email"
    delivered = run(rules_classify("report pahunch gayi hai sir ko"))
    assert delivered.skill != "email"
    no_fever = run(rules_classify("bukhar nahi hai, bas aaram karna hai"))
    assert no_fever.skill != "doctor"
    just_call = run(rules_classify("mummy ko video call karna hai"))
    assert just_call.slots.category != "phone"
    crowd = run(rules_classify("2 ke aas paas log the wahan"))
    assert crowd.slots.budget is None


def test_rules_correction_new_value_wins_and_preference_negation():
    colour = run(rules_classify("arre nahi, kala nahi neela chahiye", active_flow="shopping"))
    assert colour.correction is True and colour.slots.colour == "blue"
    brand = run(rules_classify("mera matlab tha samsung nahi apple wala phone"))
    assert brand.slots.brand == "Apple"  # Title case (slot sheet)
    budget = run(rules_classify("budget badal do, 2000 nahi 3000 tak", active_flow="shopping"))
    assert str(budget.slots.budget) == "3000" and budget.correction is True
    preference = run(rules_classify("2000 se zyada nahi, earbuds dikhao"))
    assert preference.negated is False and str(preference.slots.budget) == "2000"
    alternative = run(rules_classify("laptop nahi chahiye, phone chahiye"))
    assert alternative.negated is True and alternative.correction is False
    assert alternative.slots.category == "phone"


def test_rules_active_flow_followups_and_dangerous_stop():
    send = run(rules_classify("bhej do", active_flow="email"))
    assert send.intent == "email_send" and send.requires_confirmation is True
    stop = run(rules_classify("mat bhejo, pehle draft dikhao", active_flow="email"))
    # Haan wala kaam draft dikhana hai, bhejna mana hai (partial negation).
    assert stop.intent == "email_draft" and stop.negated is True
    assert stop.dangerous_action is None
    book = run(rules_classify("book kar do", active_flow="doctor"))
    assert book.dangerous_action == "book_appointment"
    payment_stop = run(rules_classify("payment mat karo abhi", active_flow="shopping"))
    assert payment_stop.negated is True and payment_stop.dangerous_action is None
    partial = run(rules_classify("order mat karo, sirf cart me daal do", active_flow="shopping"))
    assert partial.intent == "add_to_cart" and partial.dangerous_action == "add_to_cart"
    assert partial.negated is False


def test_explicit_budget_uljhan_and_size_number():
    from decimal import Decimal

    from shopping_ai.intents import explicit_budget

    assert explicit_budget("budget 2000 ya 3000, phone dikhao", None) is None
    assert explicit_budget("budget 2000, phone dikhao", None) == Decimal("2000")
    assert explicit_budget("teen hazar tak ke kale shoes size 10", None) == Decimal("3000")
    assert explicit_budget("2000 nahi 3000 tak", None) == Decimal("3000")
    assert explicit_budget("do hazar se zyada nahi, ghadi chahiye", None) == Decimal("2000")
    assert explicit_budget("1500 ke aas paas earbuds dikhao", None) == Decimal("1500")


def test_brain_prompt_teaches_paraphrase_not_keywords():
    from shopping_ai.brain import BRAIN_SYSTEM_PROMPT

    assert "formal pehenna hai" in BRAIN_SYSTEM_PROMPT
    assert "ghutne me" in BRAIN_SYSTEM_PROMPT
    assert "NOT" not in BRAIN_SYSTEM_PROMPT or "guess mat karo" in BRAIN_SYSTEM_PROMPT


def test_history_compound_condition_and_structured_understanding():
    history = run(
        rules_classify("neela wala dikhao", history=("user: mujhe shoes chahiye 2000 tak",))
    )
    assert history.skill == "shopping"
    assert history.slots.category == "shoes"
    assert str(history.slots.budget) == "2000"
    assert history.slots.colour == "blue"

    compound = run(
        rules_classify("shoes dikhao aur kal 9 baje gym reminder laga do aur bijli bill kitna hai")
    )
    assert compound.skill == "shopping"
    assert [task.intent for task in compound.pending_tasks] == ["reminder_create", "bill_query"]
    assert compound.clarification_question

    conditional = run(rules_classify("agar sasta mile to cart me daal do"))
    # Shart wala dangerous proposal null rehta hai (audit niyam):
    # shart poori hue bina proposal record hi nahi banta.
    assert conditional.dangerous_action is None
    assert conditional.conditions
    assert conditional.clarification_question
    plan = BoundedPlanner().propose(conditional, goal="agar sasta mile to cart")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)

    excluded = run(rules_classify("kala nahi chahiye, neela shoes dikhao"))
    assert "kala" in excluded.excluded_constraints
    assert excluded.goal


def test_open_vocabulary_and_speech_acts():
    bottle = run(rules_classify("water bottle chahiyee, bujet 600 takk"))
    assert bottle.intent == "requirements"
    assert bottle.slots.category == "water bottle"
    assert str(bottle.slots.budget) == "600"

    email = run(
        rules_classify("Rahul ko email likh do, vishay fees receipt, bas draft banao bhejna mat")
    )
    assert email.intent == "email_draft"
    assert email.slots.recipient == "Rahul"
    assert email.slots.subject == "fees receipt"
    assert email.dangerous_action is None

    form = run(rules_classify("pension form bharne me madad karo"))
    assert form.skill == "form" and form.slots.form_kind == "pension"  # named literal (slot sheet)
