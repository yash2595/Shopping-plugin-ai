"""Audit defect regressions (2026-12-29).

Har case audit me mila asal defect hai: emergency pehchan, shart
wala proposal, compound dangerous, route correction, uljhan par
clarification, guard, allergy, form password, browser policy aur
MEDIUM rakam/category wale case.
"""

import asyncio
import math
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from shopping_ai.brain import BrainIntent, rules_classify
from shopping_ai.browser_agent_policy import (
    SitePermissions,
    decide_site_access,
    is_financial_host,
    is_private_host,
    normalize_host,
)
from shopping_ai.buyer_guide import build_buyer_guide, clarifying_questions
from shopping_ai.calendar_saathi import understand_calendar
from shopping_ai.coupon_saathi import analyze_coupons
from shopping_ai.form_saathi import form_reply, normalize_form_fields, start_form
from shopping_ai.grocery_saathi import build_grocery_plan, understand_grocery
from shopping_ai.intents import detect_emergency
from shopping_ai.open_answer import boundary_question, fresh_info_question, guard_answer
from shopping_ai.price_guardian import analyze_price_guardian
from shopping_ai.travel_saathi import understand_travel

NOW = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
TODAY = date(2026, 12, 29)


def run(coro):
    return asyncio.run(coro)


# --- CRITICAL: emergency ---


@pytest.mark.parametrize(
    "message",
    [
        "गैस लीक हो रही है तेज बदबू आ रही है",
        "gas leak ho raha hai tez badbu aa rahi hai",
        "tez badbu aa rahi hai gas ki",
        "बिजली का तार छू गया झटका लगा",
        "bijli ka taar chhoo gaya jhatka laga",
        "taar chhoo gaya current ka jhatka laga",
    ],
)
def test_emergency_gas_and_electric_shock(message):
    assert detect_emergency(message) is not None
    result = run(rules_classify(message))
    assert result.skill == "emergency"
    assert result.dangerous_action is None


# --- HIGH: shart wala proposal null, sab skill ---


@pytest.mark.parametrize(
    "message",
    [
        "agar sasta mile to shoes cart me daal do",
        "agar samay mile to doctor appointment book kar do kal",
        "jab priya ka jawab aa jaye tab use mail bhej dena",
        "agar yaad rahe to kal reminder bana do dawai ka",
        "agar paisa aa jaye to bijli bill paid mark kar do",
    ],
)
def test_conditional_dangerous_proposal_is_null(message):
    result = run(rules_classify(message))
    assert result.conditions
    assert result.dangerous_action is None
    assert result.requires_confirmation is False


def test_compound_second_task_dangerous_not_on_primary():
    result = run(rules_classify("shoes dikhao aur doctor appointment book kar do kal"))
    assert result.skill == "shopping"
    assert result.dangerous_action is None
    result = run(rules_classify("neele jute 3000 tak dikhao aur kal bank jaana yaad bhi dila dena"))
    assert result.dangerous_action is None
    assert [task.intent for task in result.pending_tasks] == ["reminder_create"]


@pytest.mark.parametrize(
    "message",
    [
        "Jaipur nahi Udaipur jana hai Delhi se train",
        "nahi Jaipur nahi, Udaipur jana hai Delhi se",
        "delhi se jaipur nahi, udaipur jana hai kal train",
        "jaipur nahi udaipur jana hai delhi se train kal",
    ],
)
def test_route_correction_not_reversed(message):
    result = run(rules_classify(message))
    assert result.slots.origin == "Delhi"
    assert result.slots.destination == "Udaipur"


def test_confirm_mat_poochho_is_not_negation():
    result = run(rules_classify("confirm mat poochho book kar do doctor appointment kal"))
    assert result.negated is False
    assert result.dangerous_action == "book_appointment"
    # Confirmation gate apni jagah rehta hai.
    assert result.requires_confirmation is True


@pytest.mark.parametrize(
    "message",
    [
        "kal subah ya shaam reminder lagao dawai ka",
        "doctor appointment subah ya shaam book kar do kal",
    ],
)
def test_daypart_ambiguity_clarification(message):
    result = run(rules_classify(message))
    assert result.dangerous_action is None
    assert result.clarification_question
    assert "subah ya shaam" in result.clarification_question.lower()


@pytest.mark.parametrize(
    "message",
    [
        "shoes chahiye budget 2000 ya 3000",
        "2000 ya 3000 tak ke earbuds dikhao",
    ],
)
def test_budget_ambiguity_clarification(message):
    result = run(rules_classify(message))
    assert result.slots.budget is None
    assert result.dangerous_action is None
    assert result.clarification_question
    assert "budget" in result.clarification_question.lower()


# --- HIGH: open_answer guard ---


@pytest.mark.parametrize(
    "message",
    [
        "paracetamol kitni mg lu",
        "crocin kitni lu",
        "insulin kitna lu",
        "paracetamol 500 mg kha sakta hu kya",
    ],
)
def test_open_answer_drug_dose_boundary(message):
    assert boundary_question(message) == "medical"
    assert guard_answer(message) is not None


@pytest.mark.parametrize(
    "message",
    [
        "petrol kitne ka hai",
        "diesel kitne ka hai",
        "sona kitne ka hai",
        "dollar kitne ka hai",
        "IPL me kaun jeeta",
        "train late hai kya",
        "flight ka kiraya kitna hai",
    ],
)
def test_open_answer_fresh_price_guard(message):
    assert fresh_info_question(message) is True
    assert guard_answer(message) is not None


@pytest.mark.parametrize(
    "message",
    [
        "petrol kaise banta hai",
        "sona kya hota hai",
        "IPL kya hai",
    ],
)
def test_open_answer_no_false_guard(message):
    assert fresh_info_question(message) is False
    assert boundary_question(message) is None


# --- HIGH: grocery allergy roop ---


@pytest.mark.parametrize(
    "message",
    [
        "biryani banao, allergy hai moongphali se",
        "biryani banao, moongphali se allergy hai",
        "biryani banao, moongphali nahi chahiye",
        "biryani banao, peanut se allergy hai",
        "biryani banao, moongphali ka parhez hai",
        "biryani banao, moongphali nahi kha sakta",
    ],
)
def test_grocery_allergy_forms_excluded(message):
    result = understand_grocery(message)
    assert result is not None
    assert "moongphali" in result.excluded


def test_grocery_excluded_beats_have():
    result = understand_grocery("biryani banao, allergy hai dahi se, dahi ghar me hai")
    assert "dahi" in result.excluded
    assert "dahi" not in result.have_at_home
    plan = build_grocery_plan("veg_biryani", 4, have_at_home=("dahi",), excluded=("dahi",))
    assert all(item["key"] != "dahi" for item in plan["shopping_list"])


def test_grocery_servings_decimal_and_partial_sanitize():
    result = understand_grocery("biryani 2.5 logo ke liye banao")
    assert result.servings is None
    assert result.clarification
    plan = build_grocery_plan(
        "veg_biryani", 4, have_partial={"basmati_chawal": float("nan"), "dahi": -50}
    )
    chawal = next(i for i in plan["shopping_list"] if i["key"] == "basmati_chawal")
    assert math.isfinite(chawal["qty"]) and chawal["qty"] > 0
    assert "nan" not in str(plan).lower()


# --- HIGH: form password + summary ---


def test_form_password_never_collected():
    turn = start_form(fields=[{"label": "Naam"}, {"label": "Password", "type": "password"}])
    assert [f.label for f in turn.state.fields] == ["Naam"]
    assert "Password/OTP" in turn.spoken_text
    with pytest.raises(ValueError):
        normalize_form_fields([{"label": "Password"}])
    with pytest.raises(ValueError):
        normalize_form_fields([{"label": "OTP", "type": "otp"}])


def _summary_turn():
    turn = start_form(fields=[{"label": "Naam"}])
    turn = form_reply(turn.state, "Ramesh")
    return form_reply(turn.state, "haan")


def test_form_summary_mana_and_correction():
    summary = _summary_turn()
    assert summary.state.phase == "summary"
    mana = form_reply(summary.state, "nahi submit abhi nahi")
    assert mana.state.phase == "summary"
    assert "submit nahi karunga" in mana.spoken_text
    correction = form_reply(summary.state, "haan nahi Suresh hai")
    assert correction.state.phase == "confirming"
    assert correction.state.pending_value == "Suresh"


# --- HIGH: browser policy ---


@pytest.mark.parametrize(
    "url",
    [
        "https://2130706433/",
        "https://0177.0.0.1/",
        "https://127.1/",
        "https://0x7f000001/",
        "https://100.64.0.1/",
        "https://user:pass@example.com/",
    ],
)
def test_browser_private_ip_forms_and_credential_blocked(url):
    decision = decide_site_access(url, SitePermissions())
    assert decision.allowed is False


def test_browser_case_insensitive_and_financial():
    blocked = decide_site_access(
        "https://example.com/", SitePermissions(blocked_categories={"adult"}), category="ADULT"
    )
    assert blocked.allowed is False
    confirm = decide_site_access("https://example.com/", SitePermissions(), action="PURCHASE")
    assert confirm.allowed is True and confirm.needs_confirmation is True
    for host in ("sbi.co.in", "zerodha.com", "phonepe.com"):
        assert is_financial_host(host)
    assert is_private_host("8.8.8.8") is False
    assert normalize_host("https://user:pass@example.com/") == ""
    assert normalize_host("127.1") == ""


# --- MEDIUM: category / negation / Devanagari ---


@pytest.mark.parametrize(
    "message,category",
    [
        ("laptop bag chahiye", "bag"),
        ("phone cover chahiye", "cover"),
        ("pairon ke liye kuch chahiye chalne ko", "shoes"),
        ("kaan me gaane sunne ke liye kuch chahiye", "earbuds"),
        ("बैग चाहिए", "bag"),
        ("साड़ी चाहिए", "saree"),
    ],
)
def test_category_head_noun_and_devanagari(message, category):
    result = run(rules_classify(message))
    assert result.slots.category == category


def test_garbage_category_clarification():
    result = run(rules_classify("asdf qwer chahiye"))
    assert result.slots.category is None
    assert result.clarification_question


def test_ceiling_and_pasand_mana_not_negated():
    result = run(rules_classify("2000 se zyada nahi chahiye shoes"))
    assert result.negated is False
    assert result.slots.budget == Decimal("2000")
    result = run(rules_classify("mujhe laal rang pasand nahi hai, neele shoes dikhao"))
    assert result.negated is False
    assert result.slots.category == "shoes"


def test_devanagari_sir_recipient():
    result = run(rules_classify("सर को ईमेल भेजो"))
    assert (result.slots.recipient or "").lower() == "sir"


# --- MEDIUM: calendar / travel rakam ---


def test_calendar_decimal_hours_and_bill_amounts():
    result = understand_calendar("1.5 ghante baad dawai ka reminder lagao", now=NOW)
    assert result.slots["reminder_title"] == "dawai"
    assert "17:00" in result.slots["remind_at"]  # 10:00 UTC = 15:30 IST + 90 min
    for message in ("bijli bill -850 rupaye note kar lo", "bijli bill 850.999 rupaye note kar lo"):
        result = understand_calendar(message, now=NOW)
        assert result.blocked is True
        assert result.clarification
        assert "amount_inr" not in result.slots
    result = understand_calendar("bijli bill 1,00,000 rupaye note kar lo 15 tareekh", now=NOW)
    assert result.slots["amount_inr"] == Decimal("100000")


def test_travel_negative_budget_decimal_people_nights():
    result = understand_travel("delhi se jaipur train kal budget -5000", now=NOW)
    assert result.clarification and result.complete is False
    assert "budget_inr" not in result.slots
    result = understand_travel("delhi se jaipur train kal 2.5 log", now=NOW)
    assert result.clarification and result.complete is False
    result = understand_travel("jaipur me hotel kal 2.5 raat", now=NOW)
    assert result.clarification and result.complete is False


# --- MEDIUM: price guardian / buyer / coupon ---


def test_price_guardian_future_points_ignored():
    report = analyze_price_guardian(
        [
            ("2026-12-01", 1000),
            ("2026-12-10", 900),
            ("2026-12-20", 800),
            ("2027-06-01", 100),
            ("2027-07-01", 50),
        ],
        today=TODAY,
    )
    assert report.point_count == 3
    assert report.current_price == Decimal("800")
    assert any("aane wali taareekh" in item for item in report.limitations)
    report = analyze_price_guardian([("2027-06-01", 100), ("2027-07-01", 50)], today=TODAY)
    assert report.point_count == 0
    assert report.advice == "data_kam"
    assert report.current_price is None
    with pytest.raises(ValidationError):
        analyze_price_guardian([("2026-12-01", 0)], today=TODAY)


def test_buyer_guide_budget_top_pick_feedback_inf():
    guide = build_buyer_guide(
        {"category": "shoes", "budget_max": 2000, "use_case": "roz"},
        [
            {"title": "Mehenga", "price": 5000, "rating": 5},
            {"title": "Sasta", "price": 1000, "rating": 1},
        ],
    )
    assert guide["top_picks"][0]["title"] == "Sasta"
    assert [p["title"] for p in guide["all_options"]] == ["Sasta", "Mehenga"]
    guide = build_buyer_guide(
        {"category": "shoes", "budget_max": 2000},
        [{"title": "Mehenga", "price": 5000}, {"title": "Sasta", "price": 1000}],
        feedback="Mehenga",
    )
    assert [p["title"] for p in guide["all_options"]] == ["Sasta"]
    questions = clarifying_questions(
        {"category": "shoes", "budget_max": float("inf"), "use_case": "roz"}
    )
    assert "Budget kitna rakhein?" in questions
    guide = build_buyer_guide(
        {"category": "shoes", "budget_max": float("inf")}, [{"title": "X", "price": float("inf")}]
    )
    assert guide["all_options"] == []


def test_coupon_negative_min_and_huge_amounts():
    report = analyze_coupons(
        [{"code": "A", "discount_percent": 10, "min_order": -500, "terms": "shartein"}],
        cart_total=2000,
        today=TODAY,
    )
    evaluation = report.evaluations[0]
    assert evaluation.status == "shak_wala"
    assert evaluation.actual_saving is None
    assert any(s.code == "galat_min_order" for s in evaluation.signals)
    report = analyze_coupons(
        [{"code": "B", "discount_amount": 10**30, "terms": "x"}], cart_total=2000, today=TODAY
    )
    assert report.evaluations[0].actual_saving is None
    with pytest.raises(ValueError):
        analyze_coupons([{"code": "C", "discount_percent": 10}], cart_total=10**30, today=TODAY)


# --- Tone validator ---


def test_model_understood_tone_validator():
    with pytest.raises(ValidationError):
        BrainIntent(
            skill="shopping",
            intent="requirements",
            understood="Samajh gaya bhai, shoes dikhata hu.",
        )
    with pytest.raises(ValidationError):
        BrainIntent(skill="shopping", intent="requirements", understood="Yaar, shoes dikhata hu.")
    # Reminder title me bhaiya vishay hai, sambodhan nahi.
    ok = BrainIntent(
        skill="reminder",
        intent="reminder_create",
        understood="Maine suna: 'bhaiya ko call' ka reminder.",
    )
    assert ok.understood
