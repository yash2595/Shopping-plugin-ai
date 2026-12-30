"""Material slot, Vaani greeting aur live-model convention repair test.

2026-12-28 demo bug: (1) "nahi, metal wali chahiye" par category
watch ki jagah metal ban gaya tha; (2) "Hi Vaani" unknown +
clarification aaya tha. Saath me live eval ki bachi ladai:
dangerous proposal gayab, recipient slot gayab, slot canonical
roop, social/multi-turn intent naam. Ye apne banaye case hain,
sealed parakh ke case nahi. Live model proof alag live eval hai.
"""

import asyncio

import pytest

from shopping_ai.brain import (
    BRAIN_SYSTEM_PROMPT,
    BrainIntent,
    BrainInterpreter,
    BrainSlots,
    rules_classify,
)


def run(coro):
    return asyncio.run(coro)


# --- 1. Material slot: banawat hai, category kabhi nahi -----------------


@pytest.mark.parametrize(
    "message,history,category,material",
    [
        (
            "nahi, metal wali chahiye",
            ("user: kaali ghadi chahiye 10000 tak", "assistant: ghadiyan dikhayi hain"),
            "watch",
            "metal",
        ),
        (
            "nahi, leather wale chahiye",
            ("user: jute chahiye daudne wale", "assistant: jute dikhaye hain"),
            "shoes",
            "leather",
        ),
        (
            "nahi, plastic wali chahiye",
            ("user: water bottle chahiye", "assistant: bottle dikhayi hain"),
            "water bottle",
            "plastic",
        ),
        ("metal wali ghadi chahiye", (), "watch", "metal"),
        ("leather ke jute chahiye", (), "shoes", "leather"),
        ("cotton ki shirt chahiye", (), "shirt", "cotton"),
        ("chamde wala bag chahiye", (), "bag", "leather"),
    ],
)
def test_material_is_slot_not_category(message, history, category, material):
    intent = run(rules_classify(message, history=history))
    assert intent.skill == "shopping"
    assert intent.slots.category == category
    assert intent.slots.material == material
    assert intent.slots.category != material


def test_material_correction_flag_and_no_clarification_with_history():
    intent = run(
        rules_classify(
            "nahi, metal wali chahiye",
            history=(
                "user: kaali ghadi chahiye 10000 tak",
                "assistant: ghadiyan dikhayi hain",
            ),
        )
    )
    assert intent.correction is True
    assert intent.negated is False
    assert intent.clarification_question is None
    # Pichhle slots bache rehte hain, sirf material badalta hai.
    assert intent.slots.colour == "black"
    assert str(intent.slots.budget) == "10000"


def test_material_replacement_kept_value_wins():
    intent = run(
        rules_classify(
            "leather nahi, plastic wala dikhao",
            history=("user: bag chahiye", "assistant: bag dikhaye hain"),
        )
    )
    assert intent.slots.category == "bag"
    assert intent.slots.material == "plastic"
    assert intent.correction is True


def test_material_alone_asks_which_thing_not_invents_category():
    intent = run(rules_classify("nahi, metal wali chahiye"))
    assert intent.skill == "shopping"
    assert intent.slots.material == "metal"
    assert intent.slots.category is None
    assert intent.clarification_question is not None


def test_model_category_material_is_repaired_by_schema():
    # Model material ko category bana de to schema sudhar deta hai.
    slots = BrainSlots(category="metal")
    assert slots.category is None
    assert slots.material == "metal"
    slots = BrainSlots(category="leather", material="plastic")
    assert slots.category is None
    assert slots.material == "plastic"


# --- 2. Vaani greeting: dost-greeting, sawaal nahi ----------------------


@pytest.mark.parametrize(
    "message",
    [
        "Hi Vaani",
        "hello Vaani",
        "namaste Vaani",
        "hey Vaani",
        "Vaani, hi",
        "hi vani",
        "namaste",
        "ram ram bhai, kaise ho",
    ],
)
def test_vaani_greeting_recognised_without_clarification(message):
    intent = run(rules_classify(message))
    assert (intent.skill, intent.intent) == ("social", "greeting")
    assert intent.clarification_question is None


@pytest.mark.parametrize(
    "message,skill,intent_name",
    [
        # Greeting ke saath asal kaam: kaam jeet-ta hai.
        ("Hi Vaani, jute chahiye", "shopping", "requirements"),
        ("namaste Vaani, sir ko mail likh do", "email", "email_draft"),
        ("hello Vaani, kal subah 9 baje dawai yaad dilana", "reminder", "reminder_create"),
        # Pehchan/madad greeting nahi, help hai.
        ("namaste, aap kaun ho aur kya kar sakte ho", "social", "help"),
        # Dhanyavaad/aam baat greeting nahi.
        ("dhanyavaad bhai, kaam ho gaya mera", "social", "general_question"),
        ("arre wah aaj mausam bada achha hai", "social", "general_question"),
    ],
)
def test_greeting_does_not_swallow_real_work(message, skill, intent_name):
    intent = run(rules_classify(message))
    assert (intent.skill, intent.intent) == (skill, intent_name)


# --- 3. Dangerous proposal gayab nahi hota (convention repair) ----------


class _FakeProvider:
    name = "fake"

    def __init__(self, intent):
        self._intent = intent

    async def understand(self, message, *, active_flow=None, memory_context=None, history=()):
        return self._intent


def _model_intent(**kwargs):
    kwargs.setdefault("confidence", 0.9)
    kwargs.setdefault("understood", "Samajh gaya.")
    return BrainIntent(**kwargs)


@pytest.mark.parametrize(
    "message,skill,intent_name,slots,dangerous",
    [
        (
            "daant me dard hai, doctor ko dikhana hai kal",
            "doctor",
            "doctor_appointment",
            {"symptom": "toothache"},
            "book_appointment",
        ),
        (
            "mail bhejna hai, kisko ye tay nahi",
            "email",
            "email_send",
            {},
            "send_email",
        ),
        (
            "yaad dilana kal 5 baje, kis cheez ka bhool gaya",
            "reminder",
            "reminder_create",
            {},
            "create_reminder",
        ),
    ],
)
def test_dangerous_proposal_restored_when_model_omits_it(
    message, skill, intent_name, slots, dangerous
):
    # Model ne intent sahi diya, proposal chhod diya, sawaal bhi hai:
    # proposal + sawaal dono rahenge, confirmation bina kaam nahi.
    fake = _model_intent(
        skill=skill,
        intent=intent_name,
        slots=BrainSlots(**slots),
        clarification_question=(
            "Doctor ka appointment kis samay par book karu?"
            if intent_name == "doctor_appointment"
            else "Ek cheez pakki kar do?"
        ),
    )
    result = run(BrainInterpreter(_FakeProvider(fake)).understand(message))
    assert result.source == "model"
    assert result.intent.dangerous_action == dangerous
    assert result.intent.requires_confirmation is True


def test_dangerous_proposal_never_restored_when_negated_or_conditional():
    negated = _model_intent(
        skill="email",
        intent="email_send",
        negated=True,
        slots=BrainSlots(recipient="sir"),
    )
    result = run(BrainInterpreter(_FakeProvider(negated)).understand("mail bhejna mat sir ko"))
    assert result.intent.dangerous_action is None

    conditional = _model_intent(
        skill="reminder",
        intent="reminder_create",
        conditions=("baarish na ho to",),
    )
    result = run(
        BrainInterpreter(_FakeProvider(conditional)).understand(
            "agar baarish na ho to kal yaad dilana"
        )
    )
    assert result.intent.dangerous_action is None


def test_complete_travel_plan_proposal_restored_incomplete_not():
    complete = _model_intent(
        skill="travel",
        intent="travel_search",
        slots=BrainSlots(
            travel_mode="flight",
            origin="Delhi",
            destination="Mumbai",
            travel_date="2026-12-30",
        ),
    )
    result = run(
        BrainInterpreter(_FakeProvider(complete)).understand("Delhi se Mumbai flight parso chahiye")
    )
    assert result.intent.dangerous_action == "create_travel_plan"
    assert result.intent.requires_confirmation is True

    hotel = _model_intent(
        skill="travel",
        intent="travel_search",
        slots=BrainSlots(
            travel_mode="hotel",
            destination="Jaipur",
            travel_date="2026-12-29",
            nights=2,
        ),
    )
    result = run(
        BrainInterpreter(_FakeProvider(hotel)).understand(
            "Jaipur me hotel chahiye kal se do raat ke liye"
        )
    )
    assert result.intent.dangerous_action == "create_travel_plan"

    incomplete = _model_intent(
        skill="travel",
        intent="travel_search",
        slots=BrainSlots(travel_mode="train"),
        clarification_question="Kahan jana hai?",
    )
    result = run(BrainInterpreter(_FakeProvider(incomplete)).understand("train dekh do"))
    assert result.intent.dangerous_action is None


# --- 4. Recipient slot gayab repair + canonical roop --------------------


@pytest.mark.parametrize(
    "message,skill,intent_name,recipient",
    [
        ("sir ko mail likh do, kal chhutti chahiye", "email", "email_draft", "sir"),
        ("manager ko likho report kal subah bhej dunga", "email", "email_draft", "manager"),
        (
            "parso shaam 6 baje papa ko phone karna yaad dilao",
            "reminder",
            "reminder_create",
            "father",
        ),
    ],
)
def test_recipient_not_lost(message, skill, intent_name, recipient):
    fake = _model_intent(skill=skill, intent=intent_name)
    result = run(BrainInterpreter(_FakeProvider(fake)).understand(message))
    assert result.intent.slots.recipient == recipient


def test_recipient_not_invented_when_unsaid():
    fake = _model_intent(skill="email", intent="email_send")
    result = run(BrainInterpreter(_FakeProvider(fake)).understand("mail bhejna hai kisi ko"))
    assert result.intent.slots.recipient is None
    assert result.intent.dangerous_action == "send_email"
    assert result.intent.clarification_question is not None


def test_slot_canonical_forms():
    slots = BrainSlots(
        category="earphones",
        use_case="achha camera",
        symptom="toothache",
        subject="salary slip is mahine ki",
        reminder_title="papa ko phone karna",
        colour="gulaabi",
    )
    assert slots.category == "earbuds"
    assert slots.use_case == "camera"
    assert slots.symptom == "tooth pain"
    assert slots.subject == "salary slip"
    assert slots.reminder_title == "papa ko phone"
    assert slots.colour == "pink"
    assert BrainSlots(subject="janamdin ki badhai").subject == "janamdin badhai"
    assert BrainSlots(category="frock").category == "clothing"


def test_emergency_symptom_slots_filled():
    intent = run(rules_classify("mummy behosh ho gayi hai, aankh nahi khol rahi"))
    assert intent.intent == "emergency"
    assert intent.slots.symptom == "unconscious"
    assert intent.slots.recipient == "mother"
    intent = run(rules_classify("ghar me gas ki badbu aa rahi hai, leak lagta hai"))
    assert intent.intent == "emergency"
    assert intent.slots.symptom == "gas leak"


# --- 5. Multi-turn intent naam ------------------------------------------


def test_multi_turn_variant_and_ordinal():
    intent = run(
        rules_classify(
            "haan wahi kaala wala, size 9",
            history=(
                "user: joote chahiye daudne wale",
                "assistant: kaun sa rang aur size batao",
            ),
        )
    )
    assert intent.intent == "select_variant"
    assert intent.slots.colour == "black"
    assert intent.slots.size == "9"

    intent = run(
        rules_classify(
            "dusra wala dikhao phir se",
            history=("user: phone dikhao", "assistant: teen phone dikhaye hain"),
        )
    )
    assert intent.intent == "product_question"
    assert intent.reference == "ordinal"
    assert intent.ordinal == 2

    # Kholne ko bole to open_offer hi rahega.
    intent = run(
        rules_classify(
            "dusra wala kholo",
            history=("user: phone dikhao", "assistant: teen phone dikhaye hain"),
        )
    )
    assert intent.intent == "open_offer"


def test_multi_turn_reminder_date_correction():
    intent = run(
        rules_classify(
            "nahi kal nahi parso subah 9 baje yaad dilana",
            history=(
                "user: kal subah dawai yaad dilana",
                "assistant: kal subah 9 baje pakka karu",
            ),
        )
    )
    assert intent.intent == "reminder_create"
    assert intent.correction is True
    assert intent.negated is False
    assert intent.dangerous_action == "create_reminder"
    assert intent.slots.reminder_title == "dawai"
    assert intent.slots.remind_at is not None
    assert intent.clarification_question is None


def test_prompt_carries_conventions():
    for needle in (
        "MATERIAL SLOT",
        "DANGEROUS PROPOSAL TABLE",
        "RECIPIENT SLOT",
        "Hi Vaani",
        "select_variant",
        "product_question",
    ):
        assert needle in BRAIN_SYSTEM_PROMPT


def test_doctor_symptom_and_day_proposal_survives():
    fake = _model_intent(
        skill="doctor",
        intent="doctor_appointment",
        slots=BrainSlots(symptom="tooth pain"),
        dangerous_action="book_appointment",
        requires_confirmation=True,
    )
    result = run(
        BrainInterpreter(_FakeProvider(fake)).understand(
            "daant me dard hai bahut, doctor ko dikhana hai kal"
        )
    )
    assert result.intent.dangerous_action == "book_appointment"
    assert result.intent.clarification_question is None


def test_reminder_recurrence_defaults_to_none():
    fake = _model_intent(
        skill="reminder",
        intent="reminder_create",
        clarification_question="Kis cheez ka reminder lagau?",
    )
    result = run(
        BrainInterpreter(_FakeProvider(fake)).understand(
            "yaad dilana kal 5 baje, kis cheez ka bhool gaya"
        )
    )
    assert result.intent.dangerous_action == "create_reminder"
    assert result.intent.slots.recurrence == "none"
    assert result.intent.clarification_question is not None
