"""Calendar saathi: Hinglish samay, clarification, bill slots, brain route."""

import asyncio
from datetime import datetime
from decimal import Decimal

from shopping_ai.brain import BrainInterpreter, rules_classify
from shopping_ai.calendar_saathi import IST, understand_calendar

# Shukravaar 25 Dec 2026, raat 9 baje IST — saare relative case isse.
NOW = datetime(2026, 12, 25, 21, 0, tzinfo=IST)


def test_kal_subah_doctor_reminder():
    result = understand_calendar(
        "kal subah 9 baje doctor ki yaad dila dena", now=NOW
    )
    assert result.intent == "reminder_create"
    assert result.complete is True
    assert result.slots["reminder_title"] == "doctor"
    assert result.slots["remind_at"] == "2026-12-26T09:00:00+05:30"
    assert result.slots["recurrence"] == "none"
    assert "Sahi hai?" in result.understood


def test_parso_shaam_and_har_roz():
    result = understand_calendar(
        "parso shaam 7 baje dawai ki yaad dilana", now=NOW
    )
    assert result.slots["remind_at"] == "2026-12-27T19:00:00+05:30"
    daily = understand_calendar(
        "har roz subah 9 baje dawai khane ki yaad dilana", now=NOW
    )
    assert daily.slots["recurrence"] == "daily"
    # Aaj subah 9 beet chuka hai; har-roz ka pehla kal subah hai.
    assert daily.slots["remind_at"] == "2026-12-26T09:00:00+05:30"


def test_ambiguous_and_invalid_time_clarification_no_guess():
    ambiguous = understand_calendar(
        "kal 9 baje doctor ki yaad dila", now=NOW
    )
    assert ambiguous.complete is True  # proposal record, sawaal rokta hai
    assert "subah" in ambiguous.clarification
    assert "remind_at" not in ambiguous.slots

    invalid = understand_calendar(
        "kal subah 25 baje doctor ki yaad dila", now=NOW
    )
    assert invalid.complete is False
    assert invalid.clarification

    past = understand_calendar(
        "aaj subah 9 baje doctor ki yaad dila", now=NOW
    )
    assert past.complete is False
    assert "beet chuka" in past.clarification

    no_time = understand_calendar("kal doctor ki yaad dila", now=NOW)
    # Title saaf hai: proposal banta hai, exact samay invent nahi hota;
    # confirmation par samay pakka hoga.
    assert no_time.complete is True
    assert no_time.clarification  # samay ka sawaal, andaza nahi
    assert "remind_at" not in no_time.slots
    assert "confirmation par pakka" in no_time.understood


def test_bill_create_slots_and_query_no_invented_amount():
    created = understand_calendar("har somvaar bill bharna hai", now=NOW)
    assert created.intent == "bill_create"
    assert created.complete is True
    assert created.slots["recurrence"] == "weekly"
    assert created.slots["due_date"] == "2026-12-28"  # agla somvaar
    assert "amount_inr" not in created.slots

    query = understand_calendar("bijli ka bill kitna hai", now=NOW)
    assert query.intent == "bill_query"
    assert "amount_inr" not in query.slots
    assert "due_date" not in query.slots

    recharge = understand_calendar("recharge khatm kab hoga", now=NOW)
    assert recharge.intent == "bill_query"
    assert recharge.slots["bill_kind"] == "recharge"

    with_amount = understand_calendar(
        "bijli ka bill 850 rupaye hai 15 tareekh due hai", now=NOW
    )
    assert with_amount.slots["amount_inr"] == Decimal("850")
    assert with_amount.slots["due_date"] == "2027-01-15"


def test_bill_mark_paid_and_negation():
    paid = understand_calendar("bijli ka bill bhar diya", now=NOW)
    assert paid.intent == "bill_mark_paid"
    assert paid.complete is True

    negated = understand_calendar("reminder mat lagao", now=NOW)
    assert negated.intent == "reminder_create"
    assert negated.negated is True
    assert negated.complete is False


def test_brain_rules_calendar_confirmation_proposal():
    intent = asyncio.run(
        rules_classify(
            "kal subah 9 baje doctor ki yaad dila dena", now=NOW
        )
    )
    assert intent.skill == "reminder"
    assert intent.intent == "reminder_create"
    assert intent.dangerous_action == "create_reminder"
    assert intent.requires_confirmation is True
    assert intent.slots.reminder_title == "doctor"  # lowercase title (slot sheet)
    assert intent.slots.remind_at == "2026-12-26T09:00:00+05:30"

    query = asyncio.run(rules_classify("bijli ka bill kitna hai", now=NOW))
    assert query.skill == "bill"
    assert query.intent == "bill_query"
    assert query.dangerous_action is None
    assert query.slots.amount_inr is None


def test_emergency_beats_reminder():
    brain = BrainInterpreter(provider=None)
    result = asyncio.run(
        brain.understand("seene me dard hai, kal subah doctor ki yaad dila")
    )
    assert result.intent.skill == "emergency"
    assert result.intent.intent == "emergency"
    assert result.source == "emergency_rules"


def test_shopping_and_doctor_not_stolen():
    assert understand_calendar("phone dikhao 15000 ke andar", now=NOW) is None
    assert understand_calendar("doctor ko dikhana hai kal", now=NOW) is None
