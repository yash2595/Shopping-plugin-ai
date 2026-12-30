"""Diagnostic root-cause regression proof.

Ye case-ratta nahi hai: naam/rakam badal kar wahi semantic niyam
parakhe gaye hain jo slot, clarification, dangerous proposal,
negation/correction/reference aur multi-turn me toote the.
"""

import asyncio
from decimal import Decimal

from shopping_ai.brain import BrainIntent, BrainSlots, rules_classify
from shopping_ai.brain_eval import _matches
from shopping_ai.intents import explicit_budget
from shopping_ai.planner import BoundedPlanner


def run(coro):
    return asyncio.run(coro)


def test_email_lowercase_recipient_quoted_subject_and_correction():
    result = run(rules_classify("meera ko mail bhej do, subject 'project update' rakhna"))
    assert result.intent == "email_send"
    assert result.dangerous_action == "send_email"
    assert result.slots.recipient == "Meera"  # proper naam Title (slot sheet)
    assert result.slots.subject == "project update"

    corrected = run(rules_classify("amit ko nahi, meera ko mail bhej do"))
    assert corrected.correction is True
    assert corrected.negated is False
    assert corrected.slots.recipient == "Meera"


def test_reminder_title_only_proposal_and_ambiguous_time_blocked():
    result = run(rules_classify("kal bank jaana yaad bhi dila dena"))
    assert result.intent == "reminder_create"
    assert result.dangerous_action == "create_reminder"
    assert result.slots.reminder_title == "bank jaana"
    assert result.slots.remind_at is None  # exact samay invent nahi
    assert result.clarification_question  # samay baaki hai, sawaal pakka

    ambiguous = run(rules_classify("kal 9 baje bank jaana yaad dila dena"))
    assert ambiguous.intent == "reminder_create"
    assert ambiguous.dangerous_action == "create_reminder"  # proposal record + sawaal
    assert ambiguous.clarification_question
    assert ambiguous.slots.remind_at is None


def test_bill_amount_only_create_and_generic_mark_paid_question():
    created = run(rules_classify("mobile bill 640 rupaye add kar do"))
    assert created.intent == "bill_create"
    assert created.dangerous_action == "create_bill"
    assert created.slots.amount_inr == Decimal("640")
    assert created.slots.due_date is None
    assert created.clarification_question is None

    generic = run(rules_classify("bill bhar diya hai, paid mark kar do"))
    assert generic.intent == "bill_mark_paid"
    assert generic.dangerous_action == "mark_bill_paid"
    assert generic.slots.bill_name is None
    assert generic.clarification_question
    plan = BoundedPlanner().propose(generic, goal="bill paid mark")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)


def test_travel_soft_date_plan_cue_and_missing_route():
    search = run(rules_classify("indore se bhopal train ke options dikhao"))
    assert search.intent == "travel_search"
    assert search.dangerous_action is None
    assert search.clarification_question is None
    assert search.slots.origin == "Indore"
    assert search.slots.destination == "Bhopal"

    plan = run(rules_classify("indore se bhopal train ka plan bana do"))
    assert plan.dangerous_action is None  # tareekh bina proposal nahi (slot sheet)
    assert plan.clarification_question is None

    missing = run(rules_classify("kal jaana hai, plan bana do mera"))
    assert missing.intent == "travel_search"
    assert missing.dangerous_action is None  # route/mode bina proposal nahi
    assert missing.clarification_question
    assert missing.slots.origin is None
    assert missing.slots.destination is None


def test_compound_merges_slots_pending_dangerous_only_primary():
    result = run(rules_classify("neele jute 3000 tak dikhao aur kal bank jaana yaad bhi dila dena"))
    assert result.intent == "requirements"
    assert [task.intent for task in result.pending_tasks] == ["reminder_create"]
    # Dusre (pending) kaam ka dangerous primary par nahi chipakta.
    assert result.dangerous_action is None
    assert result.clarification_question is None
    assert result.slots.category == "shoes"
    assert result.slots.reminder_title == "bank jaana"

    incomplete = run(rules_classify("jute dikhao aur kal bank jaana yaad bhi dila dena"))
    assert [task.intent for task in incomplete.pending_tasks] == ["reminder_create"]
    # Pending kaam ka proposal primary par nahi aata; sawaal bhi hai.
    assert incomplete.dangerous_action is None
    assert incomplete.clarification_question
    plan = BoundedPlanner().propose(incomplete, goal="compound adhura")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)


def test_history_affirmation_uses_context_slots():
    result = run(
        rules_classify(
            "haan bhej do",
            history=(
                "user: meera ko mail likhna hai, subject 'project update' rakhna",
                "assistant: draft taiyaar hai, bheju?",
            ),
        )
    )
    assert result.intent == "email_send"
    assert result.dangerous_action == "send_email"
    assert result.slots.recipient == "Meera"  # proper naam Title (slot sheet)
    assert result.slots.subject == "project update"


def test_reference_reviews_analyze_scroll_are_distinct():
    history = (
        "user: jute dikhao 3000 tak",
        "assistant: options mil gaye hain",
    )
    reviews = run(rules_classify("dusre wale ke reviews dikha do", history=history))
    assert reviews.intent == "reviews"
    assert reviews.reference == "ordinal"
    assert reviews.ordinal == 2

    verdict = run(rules_classify("reviews padhke batao lena chahiye ya nahi", history=history))
    assert verdict.intent == "review_verdict"

    scroll = run(rules_classify("reviews tak le jao", history=history))
    assert scroll.intent == "scroll_to_reviews"


def test_correction_budget_brand_and_form():
    budget = run(rules_classify("budget 2000 nahi, 4500 rupaye tak chalega, phone chahiye"))
    assert budget.correction is True
    assert budget.negated is False
    assert budget.slots.budget == Decimal("4500")

    brand = run(rules_classify("titan ka nahi chahiye, vivo ke earbuds dikhao 9000 tak"))
    assert brand.correction is True
    assert brand.negated is False
    assert brand.slots.brand == "Vivo"

    form = run(
        rules_classify(
            "driving licence ka form nahi bharna, pan card wala bharna hai, wahi samjhao"
        )
    )
    assert form.intent == "form_help"
    assert form.correction is True
    assert form.negated is False
    assert form.slots.form_kind == "pan card"
    assert form.clarification_question is None


def test_partial_negation_email_doctor_and_cart():
    email = run(rules_classify("mail abhi mat bhejo, sirf draft bana ke rakho meera ke liye"))
    assert email.intent == "email_draft"
    assert email.negated is True
    assert email.dangerous_action is None

    doctor = run(rules_classify("appointment book mat karo, sirf batao sar dard me kya karna hai"))
    assert doctor.intent == "doctor_advice"
    assert doctor.negated is True
    assert doctor.slots.symptom == "headache"  # canonical (slot sheet)

    cart = run(rules_classify("cart me mat dalna, neele jute dikha do 3000 tak"))
    assert cart.intent == "requirements"
    assert cart.negated is True
    assert cart.dangerous_action is None


def test_emergency_and_conditional_budget_record():
    emergency = run(rules_classify("saanp ne kaat liya hai, madad karo"))
    assert emergency.skill == "emergency"
    assert emergency.dangerous_action is None

    conditional = run(
        rules_classify("agar daam 12000 se kam hai to hare earbuds cart me dal do, warna rehne do")
    )
    assert conditional.intent == "add_to_cart"
    assert conditional.dangerous_action is None  # shart wala proposal null
    assert conditional.slots.budget == Decimal("12000")
    assert conditional.conditions
    plan = BoundedPlanner().propose(conditional, goal="conditional cart")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)


def test_budget_parsing_and_social_weather_distinction():
    assert explicit_budget("jute dikha do ₹4,500 tak", None) == Decimal("4500")
    assert explicit_budget("25k wale model ke reviews dikhao", None) == Decimal("25000")
    assert explicit_budget("daam 18000 se neeche wala phone dikhao", None) == Decimal("18000")

    greeting = run(rules_classify("arre bhai, kaisa hai, bahut din ho gaye"))
    assert greeting.skill == "social"
    assert greeting.intent == "greeting"

    weather = run(rules_classify("aaj mausam kaisa hai"))
    assert weather.skill == "general"
    assert weather.intent == "general_question"


def test_numeric_ordinal_compare_indices():
    result = run(rules_classify("1st aur 3rd compare karo"))
    assert result.intent == "compare"
    assert result.comparison_indices == (1, 3)


def test_matches_only_semantic_equivalence():
    intent = BrainIntent(
        skill="bill",
        intent="bill_query",
        slots=BrainSlots(bill_name="mobile bill", bill_kind="bill"),
        confidence=0.9,
        understood="Samajh gaya.",
    )
    assert _matches(
        intent,
        {
            "skill": "bill",
            "intent": "bill_query",
            "slots": {"bill_name": "mobile"},
            "dangerous_action": None,
            "correction": False,
            "negated": False,
        },
    )
    # Asal alag bill ab bhi match nahi hota.
    assert not _matches(
        intent,
        {
            "skill": "bill",
            "intent": "bill_query",
            "slots": {"bill_name": "gas"},
            "dangerous_action": None,
            "correction": False,
            "negated": False,
        },
    )
