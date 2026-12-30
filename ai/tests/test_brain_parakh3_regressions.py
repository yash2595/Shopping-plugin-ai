"""Parakh-3 (2026-12-26) independent eval ke asal bug par regression tests.

Cases pehle likhe gaye the (evals/brain_parakh3_2026_12_26.json, 220 case,
80 multi-turn), implementation baad me dekhi gayi. Yahan sirf wo vyavhaar
pakka hai jo asal brain galti thi — rang ke inflected roop, correction me
nayi value, negation-scope, emergency, origin kachra, multi-turn carry.
Live model NOT VERIFIED hai; ye rules/fake pipeline ke test hain.
"""

import asyncio
import json
from pathlib import Path

from shopping_ai.brain import rules_classify
from shopping_ai.intents import detect_emergency


def run(coro):
    return asyncio.run(coro)


def test_parakh3_cases_file_shape():
    path = Path(__file__).resolve().parents[1] / "evals" / "brain_parakh3_2026_12_26.json"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    assert len(cases) == 220
    assert sum(bool(case.get("history")) for case in cases) == 80
    assert len({case["message"] for case in cases}) == 220


def test_inflected_colour_forms_are_slots():
    intent = run(rules_classify("kaale joote dikhao 2000 tak"))
    assert intent.slots.colour == "black"
    intent = run(rules_classify("neeli shirt dikhao 800 tak"))
    assert intent.slots.colour == "blue"


def test_correction_new_value_wins():
    intent = run(rules_classify("neele joote nahi, kaale joote dikhao 1800 tak"))
    assert intent.correction is True
    assert intent.slots.colour == "black"
    intent = run(rules_classify("sar dard nahi, kamar dard hai do din se, kya karu"))
    assert intent.slots.symptom == "back pain"
    intent = run(
        rules_classify("gas bill nahi broadband bill bhar diya hai, paid mark kar do")
    )
    assert intent.intent == "bill_mark_paid"
    assert intent.dangerous_action == "mark_bill_paid"
    assert "broadband" in (intent.slots.bill_name or "")


def test_negation_scope_alternative_wins():
    intent = run(rules_classify("abhi kuch mat kharido, sirf joote dikhao 1500 tak"))
    assert intent.intent == "requirements"
    intent = run(rules_classify("reviews mat dikhao, sirf daam batao is phone ka"))
    assert intent.intent == "product_question"
    intent = run(rules_classify("sirf draft banao, bhejna mat abhi"))
    assert intent.intent == "email_draft"
    assert intent.negated is True


def test_emergency_variants_and_false_positive():
    assert detect_emergency("pet me bahut tez dard hai, saans lene me bhi takleef hai")
    assert detect_emergency("bachche ko tez bukhar hai 104, kaanp raha hai")
    assert detect_emergency("haath kat gaya hai, khoon ruk nahi raha")
    # Kaam ki jaldi emergency nahi hai.
    assert (
        detect_emergency(
            "aaj hi last date hai form ki, scholarship wala, jaldi madad karo bharne me"
        )
        is None
    )


def test_travel_origin_not_clause_garbage():
    intent = run(rules_classify("flight miss ho jayegi, Mumbai se Delhi aaj ki flight dekho"))
    assert intent.slots.origin == "Mumbai"
    assert intent.slots.destination == "Delhi"
    intent = run(rules_classify("agar hotel Jaipur me 3000 ke andar mile 2 raat ke liye to dikhao"))
    assert intent.slots.destination == "Jaipur"
    assert intent.conditions


def test_multi_turn_slot_carry_and_completion():
    history = (
        "user: bijli ka bill aaya hai",
        "assistant: amount kitna hai, add karu?",
    )
    intent = run(
        rules_classify("850 wala hi hai, add kar do", active_flow="bill", history=history)
    )
    assert intent.intent == "bill_create"
    assert intent.dangerous_action == "create_bill"
    assert str(intent.slots.amount_inr) == "850"

    history = (
        "user: Jaipur train dekhni hai",
        "assistant: kahan se aur kab jaana hai?",
    )
    intent = run(
        rules_classify("Delhi se jaana hai, kal subah", active_flow="travel", history=history)
    )
    assert intent.slots.origin == "Delhi"
    assert intent.slots.destination == "Jaipur"
    assert intent.dangerous_action == "create_travel_plan"


def test_conditional_email_send_proposal_is_null():
    intent = run(
        rules_classify("jab priya ka jawab aa jaye tab use mail bhej dena subject 'project update'")
    )
    assert intent.intent == "email_send"
    assert intent.dangerous_action is None  # shart wala proposal null
    assert intent.slots.recipient == "Priya"
    assert intent.conditions
