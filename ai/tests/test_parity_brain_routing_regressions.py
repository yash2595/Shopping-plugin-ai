"""Parity brain routing regressions (live audit saboot).

Audit me mila tha:
- "shortcut banao" general gaya, "mera subah wala kaam chalao"
  reminder_list bana.
- "roz subah 8 baje schedule karo" reminder_create + bekaar
  clarification aaya.
- Buyer guide me budget 50000 slot null raha.
- Sirf grocery list ("aata, chawal, dal, doodh") par dish
  poochha/invent hua.

Ab pehchan deterministic hai: rules par bhi, aur model galat
route de tab bhi sahi route/intent/slots aate hain. Poora kaam
confirmation gate (dangerous proposal) par rukta hai, adhura
kaam clarification par — bekaar sawaal nahi, guess bhi nahi.
"""

import asyncio
from decimal import Decimal

from shopping_ai.brain import (
    BrainIntent,
    BrainInterpreter,
    BrainSlots,
    rules_classify,
)
from shopping_ai.planner import BoundedPlanner


def run(coro):
    return asyncio.run(coro)


class MisroutingModel:
    """Live audit wali galat route dene wala fake model."""

    name = "fake_model"

    def __init__(self, intent):
        self.intent = intent
        self.calls = 0

    async def understand(self, message, *, active_flow=None, history=()):
        self.calls += 1
        return self.intent


def wrong(skill, name, **updates):
    updates.setdefault("confidence", 0.9)
    updates.setdefault("understood", "Samajh gaya.")
    return BrainIntent(skill=skill, intent=name, **updates)


# --- Shortcut --------------------------------------------------------


def test_shortcut_banao_general_nahi_shortcut_route():
    intent = run(rules_classify("shortcut banao"))
    assert (intent.skill, intent.intent) == ("shortcut", "shortcut_create")
    # Kaam/bol baki hai: sawaal compulsory, proposal gate par hai.
    assert intent.clarification_question
    assert intent.dangerous_action == "create_shortcut"
    assert intent.requires_confirmation is True


def test_saved_kaam_chalao_reminder_list_nahi_shortcut_run():
    intent = run(rules_classify("mera subah wala kaam chalao"))
    assert (intent.skill, intent.intent) == ("shortcut", "shortcut_run")
    assert intent.slots.shortcut_phrase == "mera subah wala kaam chalao"
    assert intent.clarification_question is None
    assert intent.dangerous_action == "run_shortcut"
    assert intent.requires_confirmation is True
    plan = BoundedPlanner().propose(intent, goal="mera subah wala kaam chalao")
    assert plan.status == "awaiting_confirmation"


def test_shortcut_mana_par_proposal_nahi():
    for message in ("shortcut mat banao", "mera subah wala kaam mat chalao"):
        intent = run(rules_classify(message))
        assert intent.skill == "shortcut", message
        assert intent.negated is True, message
        assert intent.dangerous_action is None, message
        assert intent.requires_confirmation is False, message


def test_model_shortcut_ko_general_bole_tab_bhi_shortcut():
    model = MisroutingModel(wrong("general", "general_question"))
    result = run(BrainInterpreter(model).understand("shortcut banao"))
    assert result.source == "model"
    assert (result.intent.skill, result.intent.intent) == (
        "shortcut",
        "shortcut_create",
    )


def test_model_saved_kaam_ko_reminder_list_bole_tab_bhi_shortcut_run():
    model = MisroutingModel(wrong("reminder", "reminder_list"))
    result = run(
        BrainInterpreter(model).understand("mera subah wala kaam chalao")
    )
    assert (result.intent.skill, result.intent.intent) == (
        "shortcut",
        "shortcut_run",
    )
    assert result.intent.requires_confirmation is True


# --- Scheduled -------------------------------------------------------


def test_schedule_karo_reminder_nahi_scheduled_route():
    intent = run(rules_classify("roz subah 8 baje schedule karo"))
    assert (intent.skill, intent.intent) == ("scheduled", "scheduled_create")
    assert intent.slots.recurrence == "daily"
    assert intent.slots.run_at is not None
    assert intent.slots.run_at.endswith("T08:00:00+05:30")
    # Kaam ka naam asal me baki hai, wahi ek sawaal hai.
    assert "kaunsa kaam" in intent.clarification_question
    assert intent.dangerous_action == "create_scheduled_task"
    assert intent.requires_confirmation is True


def test_schedule_poora_kaam_bekaar_clarification_nahi():
    intent = run(rules_classify("roz subah 8 baje news schedule karo"))
    assert (intent.skill, intent.intent) == ("scheduled", "scheduled_create")
    assert intent.slots.schedule_title == "news"
    assert intent.slots.recurrence == "daily"
    assert intent.slots.run_at.endswith("T08:00:00+05:30")
    assert intent.clarification_question is None
    assert intent.dangerous_action == "create_scheduled_task"
    assert intent.requires_confirmation is True
    plan = BoundedPlanner().propose(
        intent, goal="roz subah 8 baje news schedule karo"
    )
    assert plan.status == "awaiting_confirmation"


def test_model_schedule_ko_reminder_bole_tab_bhi_scheduled():
    model = MisroutingModel(
        wrong(
            "reminder",
            "reminder_create",
            slots=BrainSlots(reminder_title="news", recurrence="daily"),
            dangerous_action="create_reminder",
            requires_confirmation=True,
            clarification_question="Kis cheez ki yaad dilau?",
        )
    )
    result = run(
        BrainInterpreter(model).understand("roz subah 8 baje schedule karo")
    )
    intent = result.intent
    assert (intent.skill, intent.intent) == ("scheduled", "scheduled_create")
    # Model/history se aaya title kami bhar deta hai: bekaar
    # clarification gayab, confirmation gate bana rehta hai.
    assert intent.slots.schedule_title == "news"
    assert intent.clarification_question is None
    assert intent.dangerous_action == "create_scheduled_task"
    assert intent.requires_confirmation is True


def test_reminder_schedule_shabd_bina_reminder_hi_rahega():
    intent = run(
        rules_classify("kal subah 9 baje doctor ki yaad dila dena")
    )
    assert (intent.skill, intent.intent) == ("reminder", "reminder_create")


# --- Buyer guide -----------------------------------------------------


def test_buyer_guide_budget_slot_null_nahi():
    intent = run(rules_classify("buyer guide banao budget 50000"))
    assert (intent.skill, intent.intent) == ("buyer_guide", "buyer_guide")
    assert intent.slots.budget == Decimal("50000")
    # Cheez baki hai, wahi sawaal hai; budget dobara nahi poochha.
    assert "kis cheez" in intent.clarification_question.casefold()


def test_buyer_guide_category_budget_dono_slot():
    intent = run(
        rules_classify("50000 budget me laptop ka buyer guide banao")
    )
    assert (intent.skill, intent.intent) == ("buyer_guide", "buyer_guide")
    assert intent.slots.category == "laptop"
    assert intent.slots.budget == Decimal("50000")
    assert intent.clarification_question is None
    assert intent.dangerous_action is None


def test_model_buyer_guide_budget_chhod_de_tab_bhi_slot_bharega():
    model = MisroutingModel(
        wrong(
            "shopping",
            "requirements",
            slots=BrainSlots(category="laptop"),
        )
    )
    result = run(
        BrainInterpreter(model).understand(
            "laptop ka buyer guide banao budget 50000"
        )
    )
    assert (result.intent.skill, result.intent.intent) == (
        "buyer_guide",
        "buyer_guide",
    )
    assert result.intent.slots.category == "laptop"
    assert result.intent.slots.budget == Decimal("50000")


def test_model_shopping_budget_chhod_de_tab_bhi_slot_bharega():
    model = MisroutingModel(
        wrong(
            "shopping",
            "requirements",
            slots=BrainSlots(category="laptop"),
        )
    )
    result = run(
        BrainInterpreter(model).understand("laptop chahiye budget 50000")
    )
    assert result.intent.slots.budget == Decimal("50000")


# --- Grocery sirf-list -----------------------------------------------


def test_grocery_list_dish_nahi_poochhti_invent_nahi_karti():
    intent = run(rules_classify("aata, chawal, dal, doodh"))
    assert (intent.skill, intent.intent) == ("shopping", "grocery_list")
    assert intent.slots.grocery_items == "aata, chawal, dal, doodh"
    assert intent.slots.dish is None
    assert intent.slots.servings is None
    assert intent.clarification_question is None


def test_grocery_list_matra_ke_saath():
    intent = run(rules_classify("2 kg aata, 1 litre doodh, cheeni, namak"))
    assert intent.intent == "grocery_list"
    assert intent.slots.grocery_items == "2 kg aata, 1 litre doodh, cheeni, namak"
    assert intent.clarification_question is None


def test_model_list_par_dish_invent_kare_tab_bhi_list():
    model = MisroutingModel(
        wrong(
            "shopping",
            "grocery_recipe",
            slots=BrainSlots(dish="khichdi"),
            clarification_question="Kitne logo ke liye banana hai?",
        )
    )
    result = run(
        BrainInterpreter(model).understand("aata, chawal, dal, doodh")
    )
    assert result.intent.intent == "grocery_list"
    assert result.intent.slots.dish is None
    assert result.intent.slots.grocery_items == "aata, chawal, dal, doodh"
    assert result.intent.clarification_question is None


def test_recipe_wali_baat_grocery_recipe_hi_rahegi():
    intent = run(rules_classify("biryani banani hai 4 logo ke liye"))
    assert intent.intent == "grocery_recipe"
    assert intent.slots.dish == "veg_biryani"
    assert intent.slots.servings == 4


def test_grocery_list_cart_proposal_confirmation_gate_par():
    intent = run(
        rules_classify("aata, chawal, dal, doodh cart me dal do")
    )
    assert intent.intent == "grocery_list"
    assert intent.dangerous_action == "add_to_cart"
    assert intent.requires_confirmation is True
