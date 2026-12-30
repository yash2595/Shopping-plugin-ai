"""Vaani verification (2026-12-29) me mile defect ke regression test.

Har test asal ghumavdaar line / kinare wale data par hai jo pehle
galat samjha ya crash hota tha. Live model/mic NOT VERIFIED hai;
ye rules aur fake transport ke test hain.
"""

import asyncio
import io
import wave
from datetime import date
from decimal import Decimal

import pytest

from shopping_ai.brain import BrainInterpreter, brain_reply_text, rules_classify
from shopping_ai.buyer_guide import build_buyer_guide
from shopping_ai.coupon_saathi import analyze_coupons
from shopping_ai.form_saathi import form_reply, start_form
from shopping_ai.grocery_saathi import build_grocery_plan, understand_grocery
from shopping_ai.intents import social_fallback
from shopping_ai.market_dialogue import MarketDraft, collect_general_details
from shopping_ai.open_answer import rules_open_answer
from shopping_ai.price_guardian import analyze_price_guardian
from shopping_ai.providers.base import ProviderError
from shopping_ai.providers.speech import AudioService, SpeechProvider, SpeechSettings
from shopping_ai.review_trust import analyze_review_trust
from shopping_ai.voice import AudioClip

httpx = pytest.importorskip("httpx")


def run(coro):
    return asyncio.run(coro)


# --- Brain: layman line ---


def test_budget_ke_neeche_bhi_ceiling_hai():
    intent = run(rules_classify("5000 ke neeche ek achha sa headphone batao gym ke liye"))
    assert intent.skill == "shopping"
    assert intent.slots.category == "headphones"
    assert intent.slots.budget == Decimal("5000")


def test_zara_kriya_visheshan_brand_nahi():
    intent = run(rules_classify("mujhe samajh nahi aaya, dobara batao zara"))
    assert intent.slots.brand is None
    assert intent.slots.category != "zara"
    # Asal brand wala sandarbh ab bhi pakda jata hai.
    intent = run(rules_classify("zara ki shirt chahiye 2000 tak ki"))
    assert intent.slots.brand == "Zara"
    assert intent.slots.category == "shirt"


def test_rang_category_nahi_banta():
    intent = run(rules_classify("nahi, kaala wala nahi, safed wala chahiye tha mujhe"))
    assert intent.slots.colour == "white"
    assert intent.slots.category != "safed"


def test_koi_tension_nahi_action_negation_nahi():
    intent = run(
        rules_classify(
            "koi tension nahi hai, bas aise hi pooch raha tha, ek kurta dikha do 999 tak ka"
        )
    )
    assert intent.skill == "shopping"
    assert intent.negated is False
    assert "ye nahi karunga" not in brain_reply_text(intent)


def test_ek_cheez_do_sawaal_compound_nahi():
    intent = run(rules_classify("ye wala size 9 me milega kya, aur daam kam ho sakta hai kya"))
    assert intent.skill == "shopping"
    assert intent.pending_tasks == ()
    assert "shopping phir shopping" not in intent.understood


def test_apna_naam_vaani_hai_saarthi_nahi():
    result = run(BrainInterpreter().understand("mujhe angrezi nahi aati, hindi me baat karo"))
    assert "Vaani" in result.intent.understood
    assert "Saarthi" not in result.intent.understood
    assert "Vaani" in social_fallback("namaste").text
    assert "Saarthi" not in social_fallback("tum kaun ho").text


# --- Grocery ---


def test_dal_makhani_rajma_ghar_me_hai():
    u = understand_grocery("dal makhani banani hai 6 logo ke liye, rajma ghar me hai")
    assert u is not None and u.dish == "dal_makhani" and u.servings == 6
    assert "rajma_dal" in u.have_at_home
    plan = build_grocery_plan(u.dish, u.servings, have_at_home=u.have_at_home)
    keys = {e["key"] for e in plan["shopping_list"]}
    assert "urad_dal" in keys and "rajma_dal" not in keys


def test_dish_ke_saath_servings_bhi_sanket_hai():
    u = understand_grocery("paneer butter masala 4 logo ke liye, pyaaz nahi dalna")
    assert u is not None and u.dish == "paneer_butter_masala" and u.servings == 4
    assert "pyaaz" in u.excluded


def test_kuch_meetha_banana_hai_clarification():
    u = understand_grocery("kuch meetha banana hai ghar par")
    assert u is not None and u.dish is None and u.clarification


# --- Khula jawab ---


def test_baarish_taaza_jaankari_hai():
    answer = rules_open_answer("aaj baarish hogi kya, mausam kaisa rahega")
    assert answer.kind == "fresh_info_unavailable"
    assert answer.needs_fresh_info is True


# --- Form ---


def test_correction_me_naam_ke_peeche_hai_nahi_chipakta():
    turn = start_form([{"label": "Full Name", "required": True}], title="Admission")
    turn = form_reply(turn.state, "Ramesh Kumar")
    turn = form_reply(turn.state, "nahi, mera naam Ramesh Chandra Kumar hai")
    assert turn.phase == "confirming"
    assert turn.state.pending_value == "Ramesh Chandra Kumar"
    turn = form_reply(turn.state, "haan sahi hai")
    assert turn.state.values == {"full_name": "Ramesh Chandra Kumar"}


# --- Price guardian / buyer guide / review trust kinare ---


def test_price_guardian_int_mrp_crash_nahi():
    points = [
        {"date": day, "price": price}
        for day, price in [
            ("2026-11-01", 1999),
            ("2026-11-20", 1999),
            ("2026-12-10", 1999),
            ("2026-12-28", 2999),
        ]
    ]
    result = analyze_price_guardian(
        points, claimed_discount_percent=50, mrp=5999, target_price="1800", today=date(2026, 12, 29)
    )
    assert result.advice == "ruko"
    assert any(s.code == "mrp_far_above_history" for s in result.discount_signals)
    with pytest.raises(ValueError):
        analyze_price_guardian(points, mrp=-5, today=date(2026, 12, 29))


def test_buyer_guide_decimal_keemat_aur_nakli_keemat():
    guide = build_buyer_guide(
        {"category": "headphones", "budget_max": Decimal("5000"), "use_case": "gym"},
        [
            {"title": "Decimal wala", "price": Decimal("3999"), "rating": 4.5},
            {"title": "Negative", "price": -100, "rating": 9},
            {"title": "Bool", "price": True, "rating": 5},
            {"title": "String price", "price": "2,999", "rating": 4.0},
        ],
    )
    titles = [p["title"] for p in guide["all_options"]]
    assert "Decimal wala" in titles and "String price" in titles
    assert "Negative" not in titles and "Bool" not in titles


def test_review_trust_ek_kharab_review_poori_jaanch_nahi_girata():
    good = [
        {"rating": 5, "text": f"Review number {i} alag baat ke saath theek thaak hai"}
        for i in range(10)
    ]
    trust = analyze_review_trust(
        good + [{"rating": 99, "text": "nakli rating"}, {"text": "rating gayab"}]
    )
    assert trust.total_received == 10  # sirf saaf reviews gine gaye
    assert any("chhod diye gaye" in item for item in trust.limitations)


# --- Market dialogue Hinglish rang ---


def test_market_draft_hinglish_rang_refinement():
    draft = collect_general_details(MarketDraft(), "gym ke liye earbuds chahiye")
    draft = collect_general_details(draft, "2000 ke andar")
    draft = collect_general_details(draft, "kaala rang wala")
    assert draft.attributes.get("colour") == "black"
    draft = collect_general_details(draft, "nahi, kaala nahi, safed wala kar do")
    assert draft.attributes.get("colour") == "white"
    assert draft.budget == Decimal("2000")


# --- Coupon free delivery ---


def test_coupon_free_delivery_pehchana_bachat_invent_nahi():
    report = analyze_coupons(
        [
            {
                "code": "FREEDEL",
                "text": "Free delivery on orders above 499",
                "expiry": "2027-02-01",
                "terms": "",
            }
        ],
        cart_total=499,
        today=date(2026, 12, 29),
    )
    evaluation = report.evaluations[0]
    assert any("Delivery muft" in c for c in evaluation.conditions)
    assert evaluation.actual_saving is None


# --- Speech adapter nakli audio ---


def _wav_bytes():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 80)
    return buffer.getvalue()


def test_speech_nakli_wav_server_tak_nahi_jata():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"text": "hi"})

    settings = SpeechSettings(
        stt=AudioService(
            endpoint="https://stt.example.test/v1/audio/transcriptions",
            model="m1",
            api_key="test-key",
        ),
        tts=AudioService(
            endpoint="https://tts.example.test/v1/audio/speech", model="m2", api_key="test-key"
        ),
        voice="v1",
        output_format="wav",
    )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async with SpeechProvider(settings, client=client) as speech:
                with pytest.raises(ProviderError) as caught:
                    await speech.transcribe(
                        AudioClip(format="wav", data=b"not-a-wav-file"), language="hi-Latn"
                    )
                assert caught.value.code == "SPEECH_INVALID_AUDIO"
                assert calls == []
                transcript = await speech.transcribe(
                    AudioClip(format="wav", data=_wav_bytes()), language="hi-Latn"
                )
                assert transcript.text == "hi"

    run(scenario())
