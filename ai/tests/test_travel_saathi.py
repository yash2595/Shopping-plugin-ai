"""Travel saathi: Hinglish yatra samajh, page study, compare, brain route."""

import asyncio
from datetime import datetime
from decimal import Decimal

import pytest

from shopping_ai.brain import (
    BRAIN_SYSTEM_PROMPT,
    BrainIntent,
    BrainInterpreter,
    BrainSlots,
    brain_to_meaning,
    rules_classify,
)
from shopping_ai.calendar_saathi import IST
from shopping_ai.intents import BasicInterpreter
from shopping_ai.planner import BoundedPlanner
from shopping_ai.travel_saathi import (
    TravelOption,
    compare_travel_options,
    parse_travel_options,
    understand_travel,
)

# Shukravaar 25 Dec 2026, raat 9 baje IST — saare relative case isse.
NOW = datetime(2026, 12, 25, 21, 0, tzinfo=IST)


def test_complete_train_proposal():
    result = understand_travel("Delhi se Jaipur kal train dikhao", now=NOW)
    assert result.intent == "travel_search"
    assert result.complete is True
    assert result.negated is False
    assert result.slots == {
        "travel_mode": "train",
        "origin": "Delhi",
        "destination": "Jaipur",
        "travel_date": "2026-12-26",
    }
    assert "Maine suna ye" in result.understood
    assert "Sahi hai?" in result.understood
    assert "booking ya payment bilkul nahi" in result.understood


def test_incomplete_flight_budget_clarification_no_guess():
    result = understand_travel("5000 ke andar flight", now=NOW)
    assert result.complete is False
    assert result.slots == {"travel_mode": "flight", "budget_inr": Decimal("5000")}
    assert "origin" not in result.slots
    assert "destination" not in result.slots
    assert "travel_date" not in result.slots
    assert "kahan se" in result.clarification
    assert "andaza nahi" in result.understood


def test_hotel_missing_date_clarification():
    result = understand_travel("Jaipur me hotel chahiye 2 din ke liye", now=NOW)
    assert result.complete is False
    assert result.slots["travel_mode"] == "hotel"
    assert result.slots["destination"] == "Jaipur"
    assert result.slots["nights"] == 2
    assert "travel_date" not in result.slots
    assert "tareekh" in result.clarification


def test_complete_flight_travellers_budget():
    result = understand_travel(
        "2 log kal subah Mumbai se Pune flight 8000 tak", now=NOW
    )
    assert result.complete is True
    assert result.slots == {
        "travel_mode": "flight",
        "origin": "Mumbai",
        "destination": "Pune",
        "travel_date": "2026-12-26",
        "travellers": 2,
        "budget_inr": Decimal("8000"),
    }


def test_complete_hotel_and_nights_from_dates():
    result = understand_travel(
        "Jaipur me kal se 2 raat hotel chahiye 3000 ke andar", now=NOW
    )
    assert result.complete is True
    assert result.slots["destination"] == "Jaipur"
    assert result.slots["nights"] == 2
    derived = understand_travel(
        "Jaipur me hotel kal se wapas 28 december", now=NOW
    )
    assert derived.complete is True
    assert derived.slots["return_date"] == "2026-12-28"
    assert derived.slots["nights"] == 2


def test_negation_no_action():
    for message, mode in (("train mat dikhao", "train"), ("hotel nahi chahiye", "hotel")):
        result = understand_travel(message, now=NOW)
        assert result.negated is True
        assert result.complete is False
        assert result.slots == {"travel_mode": mode}
        assert "Koi action nahi" in result.understood


def test_budget_wali_nahi_negation_nahi():
    result = understand_travel(
        "5000 se zyada nahi, Delhi se Jaipur kal flight dikhao", now=NOW
    )
    assert result.negated is False
    assert result.complete is True
    assert result.slots["budget_inr"] == Decimal("5000")


def test_corrections_mode_origin_date_travellers_budget():
    mode = understand_travel("train nahi flight chahiye Delhi se Jaipur kal", now=NOW)
    assert mode.correction is True
    assert mode.negated is False
    assert mode.slots["travel_mode"] == "flight"
    assert mode.complete is True

    origin = understand_travel(
        "arre nahi Delhi se nahi, Mumbai se Jaipur kal train dikhao", now=NOW
    )
    assert origin.correction is True
    assert origin.slots["origin"] == "Mumbai"

    day = understand_travel("kal nahi parso Delhi se Jaipur train", now=NOW)
    assert day.correction is True
    assert day.slots["travel_date"] == "2026-12-27"

    people = understand_travel(
        "2 log nahi 3 log Delhi se Jaipur kal train", now=NOW
    )
    assert people.correction is True
    assert people.slots["travellers"] == 3

    budget = understand_travel(
        "5000 nahi 8000 tak Delhi se Goa kal flight", now=NOW
    )
    assert budget.correction is True
    assert budget.slots["budget_inr"] == Decimal("8000")


def test_mode_missing_and_ambiguous_mode_clarification():
    missing = understand_travel("Delhi se Jaipur kal jana hai", now=NOW)
    assert missing.complete is False
    assert "travel_mode" not in missing.slots
    assert "train, flight ya hotel" in missing.clarification

    ambiguous = understand_travel("train ya flight Delhi se Jaipur kal", now=NOW)
    assert ambiguous.complete is False
    assert "travel_mode" not in ambiguous.slots
    assert "pehle train ya flight" in ambiguous.clarification


def test_same_city_invalid_and_past_date_clarification():
    same = understand_travel("Delhi se Delhi kal train", now=NOW)
    assert same.complete is False
    assert "ek hi shahar" in same.clarification

    past = understand_travel("Delhi se Jaipur 2026-12-20 train", now=NOW)
    assert past.complete is False
    assert "beet chuka" in past.clarification
    assert "travel_date" not in past.slots

    vague = understand_travel("Delhi se Jaipur agle hafte train", now=NOW)
    assert vague.complete is False
    assert "Pakki tareekh" in vague.clarification


def test_return_date_and_nights_mismatch():
    result = understand_travel(
        "Delhi se Jaipur kal train, wapas 28 december", now=NOW
    )
    assert result.complete is True
    assert result.slots["return_date"] == "2026-12-28"

    mismatch = understand_travel(
        "Jaipur hotel kal 2 din wapas 29 december", now=NOW
    )
    assert mismatch.complete is False
    assert "Kaunsa sahi hai" in mismatch.clarification


def test_budget_hazar_and_weekday_and_multicity():
    result = understand_travel(
        "5 hazar ke andar Delhi se Goa flight parso", now=NOW
    )
    assert result.complete is True
    assert result.slots["budget_inr"] == Decimal("5000")
    assert result.slots["travel_date"] == "2026-12-27"

    weekday = understand_travel("somvaar ko Delhi se Agra train", now=NOW)
    assert weekday.slots["travel_date"] == "2026-12-28"

    multi = understand_travel("New Delhi se Jaipur 28 december train 2 log", now=NOW)
    assert multi.slots["origin"] == "New Delhi"
    assert multi.complete is True


def test_book_kar_do_par_bhi_sirf_plan_proposal():
    result = understand_travel("Delhi se Jaipur train book kar do kal", now=NOW)
    assert result.complete is True
    assert "booking ya payment bilkul nahi" in result.understood

    cancel = understand_travel("Delhi se Jaipur train ticket cancel kar do", now=NOW)
    assert cancel.negated is True
    assert cancel.complete is False
    assert "cancel nahi kar sakta" in cancel.understood


def test_non_travel_messages_return_none():
    for message in (
        "earbuds chahiye gym ke liye",
        "kal subah 9 baje doctor ki yaad dila dena",
        "flight mode on karo",
        "train late hai kya",
        "toy train chahiye bacche ke liye",
        "bijli ka bill kitna hai",
        "kal subah daudne jaana hai, pairon ke liye kuch halka sa chahiye",
        "kal office jaana hai",
    ):
        assert understand_travel(message, now=NOW) is None, message


TRAIN_HTML = """
<html><body>
<header><div>Sale ₹999 train deals</div></header>
<main>
<div class="card"><h3>Shatabdi Express</h3><span>06:15</span><span>10:40</span>
<span>4h 25m</span><span>₹1,250</span><span>4.3/5</span></div>
<div class="card"><h3>Intercity SF</h3><span>Dep 07:30</span><span>Arr 13:05</span>
<span>5 hr 35 min</span><del>₹900</del><span>Total ₹750</span></div>
<table>
<tr><td>Duronto</td><td>23:15</td><td>04:30</td><td>5h 15m</td>
<td>Rs. 1,600</td><td>rating 4.6</td></tr>
<tr><td>Duronto</td><td>23:15</td><td>04:30</td><td>5h 15m</td>
<td>Rs. 1,600</td><td>rating 4.6</td></tr>
</table>
<ul><li><b>Garib Rath</b> 08:00 - 14:20, 380 min, ₹550, 3.9 ★</li></ul>
<div class="ad"><p>Best deals from ₹299 onwards</p></div>
</main></body></html>
"""


def test_parse_unknown_structure_cards_table_list_dedupe():
    options = parse_travel_options(TRAIN_HTML, "train")
    names = [option.name for option in options]
    assert names == ["Shatabdi Express", "Intercity SF", "Duronto", "Garib Rath"]
    shatabdi, intercity, duronto, garib = options
    assert shatabdi.departure_time == "06:15"
    assert shatabdi.arrival_time == "10:40"
    assert shatabdi.duration_minutes == 265
    assert shatabdi.price_inr == Decimal("1250")
    assert shatabdi.rating == 4.3
    assert shatabdi.rating_out_of == 5
    # Kata hua daam nahi, label wala total daam.
    assert intercity.price_inr == Decimal("750")
    assert intercity.rating is None  # page par nahi tha, invent nahi
    assert duronto.price_inr == Decimal("1600")
    assert garib.duration_minutes == 380
    assert garib.rating_out_of == 5
    assert all(option.source_text for option in options)
    assert all(option.mode == "train" for option in options)


def test_parse_hotel_and_missing_fields_stay_none():
    html = (
        "<div><h2>Hotel Pearl</h2><p>Check-in 2:00 PM</p>"
        "<p>₹2,400 per night</p><p>8.5/10</p></div>"
        "<div><h2>Zostel Jaipur</h2><p>₹899</p></div>"
    )
    pearl, zostel = parse_travel_options(html, "hotel")
    assert pearl.departure_time == "14:00"
    assert pearl.arrival_time is None
    assert pearl.duration_minutes is None
    assert pearl.rating == 8.5
    assert pearl.rating_out_of == 10
    assert zostel.price_inr == Decimal("899")
    assert zostel.rating is None
    assert zostel.departure_time is None


def test_parse_json_ld_mode_filter_and_bounded():
    html = (
        '<script type="application/ld+json">'
        '{"@type":"Hotel","name":"Hotel Pearl","offers":{"price":"2400"},'
        '"aggregateRating":{"ratingValue":"4.1","bestRating":"5"}}</script>'
        "<div><h3>Express</h3><span>06:00</span><span>₹500</span></div>"
    )
    train_options = parse_travel_options(html, "train")
    assert [o.name for o in train_options] == ["Express"]
    hotel_options = parse_travel_options(html, "hotel")
    pearl = next(o for o in hotel_options if o.name == "Hotel Pearl")
    assert pearl.price_inr == Decimal("2400")
    assert pearl.rating == 4.1

    many = "".join(
        f"<div><h3>Train {i}</h3><span>0{i % 10}:00</span><span>₹{500 + i}</span></div>"
        for i in range(40)
    )
    assert len(parse_travel_options(many, "train")) == 30
    assert parse_travel_options("", "train") == []
    assert parse_travel_options("<p>koi daam nahi</p>", "flight") == []
    with pytest.raises(ValueError):
        parse_travel_options("<p>x</p>", "bus")


def test_compare_sasta_tez_aaram_budget_split():
    options = parse_travel_options(TRAIN_HTML, "train")
    result = compare_travel_options(options, budget_inr=1000)
    assert result.cheapest.name == "Garib Rath"
    assert result.cheapest_index == 4
    assert result.fastest.name == "Shatabdi Express"
    assert result.most_comfortable.name == "Duronto"
    assert [o.name for o in result.within_budget] == ["Intercity SF", "Garib Rath"]
    assert [o.name for o in result.over_budget] == ["Shatabdi Express", "Duronto"]
    assert "Sabse sasta" in result.recommendation
    assert "Sabse tez" in result.recommendation
    assert "budget se bahar" in result.recommendation
    assert "Booking/payment main nahi karunga" in result.recommendation


def test_compare_honest_limits_and_empty():
    empty = compare_travel_options([], budget_inr=1000)
    assert empty.cheapest is None
    assert "koi option nahi mila" in empty.recommendation
    assert empty.limitations

    sparse = compare_travel_options(
        [
            {"name": "A", "price_inr": "500"},
            {"name": "B", "duration_minutes": 300},
        ],
        budget_inr=400,
    )
    assert sparse.cheapest.name == "A"
    assert sparse.fastest.name == "B"
    assert sparse.most_comfortable is None
    assert [o.name for o in sparse.over_budget] == ["A"]
    assert [o.name for o in sparse.unknown_price] == ["B"]
    joined = " ".join(sparse.limitations)
    assert "daam page par nahi" in joined
    assert "rating page par nahi" in joined
    assert "budget se bahar hai" in joined


def test_brain_rules_complete_proposal_requires_confirmation():
    intent = asyncio.run(
        rules_classify("Delhi se Jaipur kal train dikhao", now=NOW)
    )
    assert intent.skill == "travel"
    assert intent.intent == "travel_search"
    assert intent.dangerous_action == "create_travel_plan"
    assert intent.requires_confirmation is True
    assert intent.slots.travel_mode == "train"
    assert intent.slots.origin == "Delhi"
    assert intent.slots.destination == "Jaipur"
    assert intent.slots.travel_date == "2026-12-26"
    assert brain_to_meaning(intent).intent == "travel"


def test_brain_rules_incomplete_and_negated_no_dangerous():
    incomplete = asyncio.run(rules_classify("5000 ke andar flight", now=NOW))
    assert incomplete.skill == "travel"
    assert incomplete.dangerous_action is None
    assert incomplete.requires_confirmation is False
    assert incomplete.clarification_question
    assert incomplete.slots.budget_inr == Decimal("5000")
    assert incomplete.slots.origin is None

    negated = asyncio.run(rules_classify("train mat dikhao", now=NOW))
    assert negated.skill == "travel"
    assert negated.negated is True
    assert negated.dangerous_action is None


def test_brain_emergency_first_and_deterministic_route():
    brain = BrainInterpreter(None)
    emergency = asyncio.run(
        brain.understand("seene me dard hai, Delhi se Jaipur kal train dikhao")
    )
    assert emergency.intent.intent == "emergency"
    assert emergency.source == "emergency_rules"

    travel = asyncio.run(brain.understand("Delhi se Jaipur kal train dikhao"))
    assert travel.intent.intent == "travel_search"
    assert travel.source == "deterministic_route"
    assert travel.intent.dangerous_action == "create_travel_plan"


def test_brain_slots_validation_and_planner_and_prompt():
    with pytest.raises(ValueError):
        BrainSlots(travel_date="2026-12-28", return_date="2026-12-26")
    with pytest.raises(ValueError):
        BrainSlots(origin="Delhi", destination="delhi")
    with pytest.raises(ValueError):
        BrainSlots(travel_date="28-12-2026")
    # Convention: partial negation ("train mat, flight dekho") me
    # negated+dangerous allowed hai, haan wala proposal banta hai.
    partial = BrainIntent(
        skill="travel",
        intent="travel_search",
        negated=True,
        dangerous_action="create_travel_plan",
        requires_confirmation=True,
    )
    assert partial.negated is True
    intent = asyncio.run(
        rules_classify("Delhi se Jaipur kal train dikhao", now=NOW)
    )
    plan = BoundedPlanner().plan_for(intent, goal="yatra")
    titles = [step.title for step in plan.steps]
    assert any("Yatra plan" in title for title in titles)
    assert "travel_search" in BRAIN_SYSTEM_PROMPT
    assert "create_travel_plan" in BRAIN_SYSTEM_PROMPT


def test_basic_interpreter_travel_meaning():
    meaning = asyncio.run(
        BasicInterpreter().interpret("Delhi se Jaipur kal train dikhao", None)
    )
    assert meaning.intent == "travel"
    negated = asyncio.run(BasicInterpreter().interpret("train mat dikhao", None))
    assert negated.intent != "travel"


def test_option_to_dict():
    option = TravelOption(
        name="Express", mode="train", price_inr=Decimal("500"),
        source_text="Express ₹500",
    )
    assert option.to_dict()["price_inr"] == "500"
