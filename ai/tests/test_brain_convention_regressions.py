"""Brain flag convention (2026-12-26) regression tests.

Convention docs/AI-ARCHITECTURE.md me likhi hai: negated = explicit mana
hissa, correction = purani value badli, adhura dangerous kaam proposal
record + clarification, reference ordinal/previous/selected. Yahan naam/
shahar badal kar wahi niyam parakhe gaye hain, case ratta nahi.
Live model NOT VERIFIED hai; ye rules pipeline ke test hain.
"""

import asyncio

from shopping_ai.brain import rules_classify
from shopping_ai.planner import BoundedPlanner


def run(coro):
    return asyncio.run(coro)


def test_partial_negation_keeps_positive_proposal():
    intent = run(rules_classify("bus mat dekho, flight dekho Pune se Surat kal"))
    # Bus mode list me nahi hai; asal parakh train/hotel se hai.
    intent = run(rules_classify("train mat dekho, flight dekho Pune se Surat kal"))
    assert intent.negated is True
    assert intent.correction is False
    assert intent.dangerous_action == "create_travel_plan"
    assert intent.slots.travel_mode == "flight"
    plan = BoundedPlanner().propose(intent, goal="flight plan")
    assert any(step.kind == "dangerous_proposal" for step in plan.steps)


def test_direct_replacement_is_correction_not_negation():
    intent = run(rules_classify("train nahi flight dekho Pune se Surat kal"))
    assert intent.correction is True
    assert intent.negated is False
    assert intent.dangerous_action == "create_travel_plan"


def test_primary_negation_never_proposes():
    intent = run(rules_classify("pehla mat kholo"))
    assert intent.negated is True
    assert intent.actions == ()
    assert intent.dangerous_action is None
    plan = BoundedPlanner().plan_for(intent, goal="pehla mat kholo")
    assert all(step.kind != "tool" for step in plan.steps)


def test_deictic_negation_opens_other():
    intent = run(rules_classify("ye wala nahi, teesra wala kholo"))
    assert intent.negated is True
    assert intent.correction is False
    assert intent.ordinal == 3
    assert [action.tool for action in intent.actions] == ["open_offer"]


def test_incomplete_reminder_proposal_with_question():
    intent = run(rules_classify("yaad dila dena mujhe"))
    assert intent.intent == "reminder_create"
    assert intent.dangerous_action == "create_reminder"
    assert intent.requires_confirmation is True
    assert intent.clarification_question
    plan = BoundedPlanner().propose(intent, goal="reminder")
    assert all(step.kind != "dangerous_proposal" for step in plan.steps)


def test_ambiguous_reminder_time_proposal_record_with_question():
    intent = run(rules_classify("kal 9 baje bank jaana yaad dila dena"))
    assert intent.dangerous_action == "create_reminder"
    assert intent.clarification_question
    assert intent.slots.remind_at is None


def test_history_stop_cue_both_flags():
    intent = run(
        rules_classify(
            "nahi train nahi, flight dekho usi route par",
            active_flow="travel",
            history=(
                "user: Pune se Surat train dekho kal",
                "assistant: 2 trains mili hain",
            ),
        )
    )
    assert intent.correction is True
    assert intent.negated is True
    assert intent.dangerous_action == "create_travel_plan"


def test_history_reference_previous_vs_selected():
    intent = run(
        rules_classify(
            "reviews asli hain ya nakli, ye batao is wale ke",
            active_flow="shopping",
            history=(
                "user: earbuds dikhao 1500 tak",
                "assistant: ye wale ke 4.5 star hain",
            ),
        )
    )
    assert intent.intent == "review_trust"
    assert intent.reference == "previous"
    selected = run(rules_classify("ye wala dikhao"))
    assert selected.reference == "selected"


def test_market_review_paraphrase_families():
    cases = {
        "us dukkan ko chhod do jahan delivery charge zyada hai, baaki jagah bag dikhao": (
            "market_exclusions"
        ),
        "daam ke upar aur kya kya charge lagega is bag pe, poora hisaab do": "market_costs",
        "ye bag leke meri jeb kitni bachegi, hisaab laga ke bata": "market_savings",
        "kya ye bag kal tak deliver ho sakta hai, check karke batao": "market_availability",
        "bag ke riview padh ke sunao na": "reviews",
        "logon ki baaton ka nichod batao, bag me kharabi kya nikalti hai": "analyze_reviews",
        "reviews ke hisaab se ye bag lu ya chhod du": "review_verdict",
        "kahin company ne khud to nahi likhe ye reviews bag ke": "review_trust",
        "bag ke daam pe pehra bitha do, sasta hote hi khabar karna": "price_guardian",
    }
    for message, expected in cases.items():
        intent = run(rules_classify(message))
        assert intent.intent == expected, (message, intent.intent)
        assert intent.negated is False, message


def test_form_submit_partial_negation():
    intent = run(
        rules_classify("form submit mat karna, sirf bharne me madad karo passport wala")
    )
    assert intent.intent == "form_help"
    assert intent.negated is True
    assert intent.dangerous_action is None
