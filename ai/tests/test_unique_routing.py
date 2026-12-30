"""Unique round routing: naye intents, form skill, negation/emergency pehle."""

import asyncio

from shopping_ai.brain import (
    BRAIN_INTENTS,
    BrainIntent,
    BrainInterpreter,
    brain_to_meaning,
    rules_classify,
)
from shopping_ai.planner import build_plan
from shopping_ai.review_verdict import build_review_verdict


def classify(message, **kwargs):
    return asyncio.run(rules_classify(message, **kwargs))


def test_new_intents_registered_with_skills():
    assert {"review_trust", "price_guardian", "form_help"} <= set(BRAIN_INTENTS)
    assert BrainIntent(skill="form", intent="form_help", understood="ok").skill == "form"
    assert (
        BrainIntent(skill="shopping", intent="review_trust", understood="ok").intent
        == "review_trust"
    )


def test_hinglish_phrases_route():
    cases = {
        "reviews asli hain ya nakli": ("shopping", "review_trust"),
        "review par bharosa karu": ("shopping", "review_trust"),
        "daam gir raha hai kya, abhi lu ya ruku": ("shopping", "price_guardian"),
        "nakli discount hai kya": ("shopping", "price_guardian"),
        "form bharne me madad karo": ("form", "form_help"),
        "college form samjhao": ("form", "form_help"),
    }
    for message, (skill, intent) in cases.items():
        result = classify(message)
        assert (result.skill, result.intent) == (skill, intent), message
        assert result.negated is False
        assert result.dangerous_action is None


def test_form_kind_slot_only_when_spoken():
    assert classify("college form samjhao").slots.form_kind == "college"
    assert classify("sarkari form bharna hai").slots.form_kind == "sarkari"
    assert classify("form bharne me madad karo").slots.form_kind is None


def test_negation_and_emergency_still_first():
    negated = classify("form bharne me madad mat karo")
    assert negated.intent == "form_help" and negated.negated is True
    emergency = classify("seene me dard hai, form bhar do")
    assert emergency.skill == "emergency" and emergency.intent == "emergency"
    # Salah idiom negation nahi hai.
    assert classify("reviews asli hain ya nakli").negated is False
    assert classify("abhi lu ya ruku").negated is False


def test_formal_clothing_is_not_form_help():
    result = classify("office ke liye formal pehenna hai")
    assert result.intent != "form_help"


def test_brain_to_meaning_maps_new_skills():
    assert brain_to_meaning(classify("college form samjhao")).intent == "form"
    assert brain_to_meaning(classify("reviews asli hain ya nakli")).intent == "review_trust"
    assert brain_to_meaning(classify("nakli discount hai kya")).intent == "price_guardian"


def test_planner_steps_for_new_intents():
    for message, step_id in (
        ("reviews asli hain ya nakli", "review_trust"),
        ("nakli discount hai kya", "price_guardian"),
        ("college form samjhao", "form_saathi"),
    ):
        plan = build_plan(classify(message), goal=message)
        assert step_id in {step.step_id for step in plan.steps}
        assert all(step.dangerous_action is None for step in plan.steps)


def test_brain_interpreter_deterministic_route_for_new_phrases():
    brain = BrainInterpreter(provider=None)
    result = asyncio.run(brain.understand("college form samjhao"))
    assert result.intent.skill == "form"
    assert result.source in {"deterministic_route", "rules_only"}


def test_review_verdict_optional_trust_downgrades_with_reason():
    dup = {"rating": 5, "text": "Super product hai sabko lena chahiye bilkul best hai"}
    good = [
        {"rating": 5, "text": f"Review {i} battery backup badhiya hai bahut zyada"}
        for i in range(6)
    ]
    verdict = build_review_verdict([dup] * 8 + good, include_trust=True)
    assert verdict.trust is not None
    assert verdict.trust.level in {"kam_bharosa", "darmiyana_bharosa"}
    assert verdict.suggestion == "soch_kar"
    assert any("bharos" in reason for reason in verdict.reasons)
    assert "sanket" in verdict.spoken_text
    # Bina include_trust purana vyavhaar: trust None.
    plain = build_review_verdict(good)
    assert plain.trust is None
