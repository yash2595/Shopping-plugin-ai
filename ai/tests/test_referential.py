import asyncio

import pytest
from pydantic import ValidationError

from shopping_ai.brain import BrainIntent, BrainInterpreter, rules_classify
from shopping_ai.intents import BasicInterpreter, explicit_open_request
from shopping_ai.planner import BoundedPlanner
from shopping_ai.referential import parse_referential


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize(
    ("message", "intent", "tools", "ordinals"),
    [
        ("ye jo pehla product hai open kar", "open_offer", ["open_offer"], [1]),
        ("dusra wala kholo", "open_offer", ["open_offer"], [2]),
        ("ye wala", "open_offer", ["open_offer"], [None]),
        ("neeche reviews me scroll kar", "scroll_to_reviews", ["scroll_to_reviews"], [None]),
        ("reviews tak le ja", "scroll_to_reviews", ["scroll_to_reviews"], [None]),
        ("wapas upar jao", "scroll_up", ["scroll_up"], [None]),
        ("thoda neeche karo", "scroll_down", ["scroll_down"], [None]),
        ("reviews padh karke bata", "analyze_reviews", ["analyze_reviews"], [None]),
        ("reviews analyze karke batao", "analyze_reviews", ["analyze_reviews"], [None]),
        ("lena chahiye ya nahi bata", "review_verdict", ["review_verdict"], [None]),
        (
            "dusra wala kholo aur reviews padhke bata lena chahiye ya nahi",
            "review_verdict",
            ["open_offer", "analyze_reviews", "review_verdict"],
            [2, 2, 2],
        ),
    ],
)
def test_referential_commands_rules_and_brain(message, intent, tools, ordinals):
    rules = run(rules_classify(message, active_flow="shopping"))
    assert rules.intent == intent
    assert [a.tool for a in rules.actions] == tools
    assert [a.ordinal for a in rules.actions] == ordinals
    assert rules.negated is False
    assert rules.dangerous_action is None
    brain = run(BrainInterpreter().understand(message, active_flow="shopping"))
    assert brain.intent.intent == intent
    assert [a.tool for a in brain.intent.actions] == tools


def test_negated_referential_proposes_no_action():
    for message, intent, ordinal in [
        ("pehla mat kholo", "open_offer", 1),
        ("reviews mat padho", "analyze_reviews", None),
        ("neeche mat jao", "scroll_down", None),
    ]:
        rules = run(rules_classify(message, active_flow="shopping"))
        assert rules.intent == intent
        assert rules.ordinal == ordinal
        assert rules.negated is True
        assert rules.actions == ()
        assert rules.dangerous_action is None
        plan = BoundedPlanner().propose(rules, goal=message)
        assert [s for s in plan.steps if s.kind == "tool"] == []
    # Convention: negated+actions partial negation me allowed hai
    # ("ye wala nahi, dusra kholo"); primary-mana par route/guardrail
    # actions khaali rakhta hai, upar wahi parakha gaya hai.
    partial = BrainIntent(
        skill="shopping",
        intent="open_offer",
        negated=True,
        reference="ordinal",
        ordinal=2,
        actions=({"tool": "open_offer", "reference": "ordinal", "ordinal": 2},),
        understood="ye wala nahi, dusra kholo",
    )
    assert partial.negated is True and len(partial.actions) == 1


def test_partial_negation_opens_only_the_wanted_one():
    rules = run(rules_classify("pehla mat kholo, dusra kholo", active_flow="shopping"))
    assert rules.negated is False
    assert rules.correction is True
    assert [(a.tool, a.ordinal) for a in rules.actions] == [("open_offer", 2)]


def test_emergency_beats_referential_command():
    brain = run(
        BrainInterpreter().understand("seene me dard hai, dusra wala kholo", active_flow="shopping")
    )
    assert brain.intent.skill == "emergency"
    assert brain.intent.actions == ()
    assert brain.source == "emergency_rules"


def test_verdict_idiom_is_not_negation_or_purchase():
    rules = run(rules_classify("kharidna chahiye ya nahi isko", active_flow="shopping"))
    assert rules.intent == "review_verdict"
    assert rules.negated is False
    assert rules.dangerous_action is None
    assert rules.requires_confirmation is False


def test_cart_price_compare_stay_on_old_routes():
    cart = run(rules_classify("teesra wala cart me daal do", active_flow="shopping"))
    assert cart.intent == "add_to_cart" and cart.dangerous_action == "add_to_cart"
    assert cart.actions == ()
    price = run(rules_classify("dusre wale ka price batao", active_flow="shopping"))
    assert price.intent == "product_question" and price.ordinal == 2
    assert parse_referential("sasta dikhao") is None
    assert parse_referential("dusra wala dikhao") is None  # dusra option = requirements


def test_planner_orders_referential_steps_and_inserts_missing():
    intent = run(rules_classify("dusra wala kholo aur reviews padhke bata lena chahiye ya nahi"))
    plan = BoundedPlanner().propose(intent, goal="dusra kholo reviews batao")
    assert [s.tool for s in plan.steps if s.kind == "tool"] == [
        "open_offer",
        "scroll_to_reviews",
        "analyze_reviews",
        "review_verdict",
    ]
    assert all(s.ordinal == 2 for s in plan.steps if s.kind == "tool")
    # Sirf verdict bola ho tab bhi kram scroll -> analyze -> verdict hai.
    verdict = run(rules_classify("lena chahiye ya nahi bata"))
    plan = BoundedPlanner().propose(verdict, goal="lena chahiye ya nahi")
    assert [s.tool for s in plan.steps if s.kind == "tool"] == [
        "scroll_to_reviews",
        "analyze_reviews",
        "review_verdict",
    ]
    assert plan.status == "ready"  # koi dangerous step nahi, kharidna proposal nahi hai


def test_model_intent_without_actions_gets_wireable_step():
    intent = BrainIntent(
        skill="shopping",
        intent="scroll_to_reviews",
        understood="reviews tak le jana hai",
    )
    assert [a.tool for a in intent.actions] == ["scroll_to_reviews"]
    with pytest.raises(ValidationError):
        BrainIntent(
            skill="shopping",
            intent="requirements",
            actions=({"tool": "scroll_up"},),
            understood="galat jodi",
        )


def test_basic_interpreter_and_open_guard():
    meaning = run(BasicInterpreter().interpret("dusra wala kholo", None))
    assert meaning.intent == "open_offer" and meaning.ordinal == 2
    assert [a.tool for a in meaning.actions] == ["open_offer"]
    assert explicit_open_request("ye wala") is True
    assert explicit_open_request("pehla mat kholo") is False
    assert explicit_open_request("dusra wala cart me daal do") is False


def test_brain_prompt_teaches_referential_commands():
    from shopping_ai.brain import BRAIN_SYSTEM_PROMPT

    for phrase in (
        "scroll_to_reviews",
        "analyze_reviews",
        "review_verdict",
        "pehla mat kholo",
        "lena chahiye ya nahi",
    ):
        assert phrase in BRAIN_SYSTEM_PROMPT
