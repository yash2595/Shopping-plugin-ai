"""Layman slot exactness: canonical values, Devanagari, haalat-emergency.

Slot-value convention sheet (docs/AI-ARCHITECTURE.md) ke hisaab se:
beti=daughter, khaansi=cough, gulabi=pink, bill_kind sirf bill/recharge,
travel_mode sirf train/flight/hotel. Live model NOT VERIFIED hai; ye
rules fallback ke test hain.
"""

import asyncio
from datetime import datetime

from shopping_ai.brain import BrainSlots, normalize_hinglish, rules_classify
from shopping_ai.calendar_saathi import IST, understand_calendar
from shopping_ai.intents import detect_emergency
from shopping_ai.travel_saathi import understand_travel

NOW = datetime(2026, 12, 27, 10, 0, tzinfo=IST)


def classify(message, **kwargs):
    return asyncio.run(rules_classify(message, now=NOW, **kwargs))


def test_canonical_slot_values():
    slots = BrainSlots(
        recipient="beti",
        symptom="khaansi",
        colour="gulabi",
        bill_name="bijli ka bill",
        form_kind="aadhar",
        brand="samsung",
        size="l",
    )
    assert slots.recipient == "daughter"
    assert slots.symptom == "cough"
    assert slots.colour == "pink"
    assert slots.bill_name == "bijli"
    assert slots.form_kind == "aadhaar"
    assert slots.brand == "Samsung"
    assert slots.size == "L"


def test_layman_shopping_slots_word_budget():
    intent = classify(
        "bhaiya ek jute chahiye daudne ke liye, zyada mehnga mat dikhana, "
        "do hazaar tak bas"
    )
    assert intent.intent == "requirements"
    assert intent.slots.category == "shoes"
    assert intent.slots.use_case == "running"
    assert intent.slots.budget == 2000
    assert intent.negated is False


def test_devanagari_layman():
    assert "jacket" in normalize_hinglish("मुझे गर्म जैकेट चाहिए")
    intent = classify("मुझे सर्दी के लिए एक गर्म जैकेट चाहिए, काले रंग की, ढाई हज़ार तक")
    assert intent.slots.category == "jacket"
    assert intent.slots.colour == "black"
    assert intent.slots.budget == 2500
    reminder = understand_calendar("माँ को फ़ोन करना है कल शाम को, याद दिला देना", now=NOW)
    assert reminder.intent == "reminder_create"
    assert reminder.slots["reminder_title"] == "maa ko phone karna"
    # Ghadi ka samay nahi bola, andaza nahi lagega.
    assert reminder.clarification


def test_symptom_canonical_and_recipient():
    intent = classify("bacche ko khaansi hai raat bhar, neend nahi aa rahi usko, kuch batao")
    assert intent.intent == "doctor_advice"
    assert intent.slots.symptom == "cough"
    assert intent.slots.recipient == "child"
    gala = classify("gala kharab hai, awaaz bhi baith gayi hai, garam paani se theek hoga kya")
    assert gala.intent == "doctor_advice"
    assert gala.slots.symptom == "sore throat"


def test_email_draft_vs_send_layman():
    draft = classify("boss ko mail draft karo, kaam pura ho gaya hai, abhi bhejna mat")
    assert draft.intent == "email_draft"
    assert draft.negated is True
    assert draft.dangerous_action is None
    send = classify("teacher ko mail karo ki mera beta kal school nahi aayega, send kar do")
    assert send.intent == "email_send"
    assert send.dangerous_action == "send_email"
    assert send.slots.recipient == "teacher"
    assert send.negated is False


def test_bill_layman_amount_and_query():
    recharge = understand_calendar(
        "arre mera mobile recharge khatm hone wala hai, 299 wala kar do", now=NOW
    )
    assert recharge.intent == "bill_create"
    assert recharge.slots["amount_inr"] == 299
    assert recharge.slots["bill_kind"] == "recharge"
    query = understand_calendar(
        "credit card ka bill kab bharna hai, kitna aaya hai yaad nahi", now=NOW
    )
    assert query.intent == "bill_query"
    paid_question = understand_calendar(
        "bijli bill bhar diya kya maine is mahine, check karke batao", now=NOW
    )
    assert paid_question.intent == "bill_query"


def test_reminder_title_and_recurrence_layman():
    result = understand_calendar(
        "kal subah 7 baje yaad dilana, dawai leni hai papa ko", now=NOW
    )
    assert result.slots["reminder_title"] == "dawai leni"
    assert result.slots["remind_at"] == "2026-12-28T07:00:00+05:30"
    daily = understand_calendar(
        "arre mujhe yaad dilate rehna, roz raat ko sone se pehle goli khani hai",
        now=NOW,
    )
    assert daily.slots["recurrence"] == "daily"
    assert daily.slots["reminder_title"] == "goli khani"


def test_travel_bus_seema_mode_invent_nahi():
    result = understand_travel("train nahi, bus se jaana hai Delhi se Jaipur kal", now=NOW)
    assert result.slots.get("travel_mode") is None
    assert result.slots["origin"] == "Delhi"
    assert result.slots["destination"] == "Jaipur"
    assert result.clarification
    assert result.complete is False


def test_emergency_haalat_bhasha_jhoothi_nahi():
    assert detect_emergency("gas leak ho raha hai, boo aa rahi hai tez")
    assert detect_emergency("baccha talab me doob raha hai, bachao")
    assert detect_emergency("zeher kha liya hai usne, jaldi kuch karo")
    assert detect_emergency("saanp ne kaat liya pair me")
    # Jhoothi emergency nahi: bill/test/phone girna.
    assert detect_emergency("current ka bill kitna aaya hai") is None
    assert detect_emergency("khoon test karwana hai kal subah") is None
    assert detect_emergency("mera phone gir gaya, screen toot gayi") is None
    assert detect_emergency("aaj aag jaisi garmi hai bahar") is None


def test_form_kind_layman():
    intent = classify("naukri ke liye form bhar raha hoon, experience wale khane me kya likhun")
    assert intent.intent == "form_help"
    assert intent.slots.form_kind == "job application"
    # form_kind saaf hai: clarification gate nahi, pehla field
    # form_saathi flow poochhta hai (slot sheet convention).
    assert intent.clarification_question is None
