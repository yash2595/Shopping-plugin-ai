"""Devanagari Hindi vs Hinglish paired parakh.

Ek hi baat dono script me bolne par skill/intent aur mukhya slot
ek jaise aane chahiye. Ye rules fallback ki kasauti hai; live model
parakh alag hai aur yahan daava nahi hai.
"""

import asyncio

from shopping_ai.brain import normalize_hinglish, rules_classify

PAIRS = [
    ("mujhe 10000 ke andar kaali ghadi chahiye", "मुझे दस हज़ार के अंदर काली घड़ी चाहिए"),
    ("kal subah 9 baje dawai ka reminder laga do", "कल सुबह नौ बजे दवाई का रिमाइंडर लगा दो"),
    ("biryani banani hai 4 logo ke liye", "बिरयानी बनानी है चार लोगों के लिए"),
    (
        "HR ko sick leave ki mail likh do, bhejna mat abhi",
        "एचआर को सिक लीव की मेल लिख दो, भेजना मत अभी",
    ),
    ("mere seene me tez dard hai, saans nahi aa rahi", "मेरे सीने में तेज़ दर्द है, साँस नहीं आ रही"),
    ("Delhi se Jaipur train kal jana hai", "दिल्ली से जयपुर ट्रेन कल जाना है"),
    ("bijli ka bill kitna aaya hai", "बिजली का बिल कितना आया है"),
    ("250 ka 18 percent kitna hota hai", "ढाई सौ का अठारह प्रतिशत कितना होता है"),
    ("nahi, metal wali ghadi chahiye", "नहीं, मेटल वाली घड़ी चाहिए"),
    (
        "khichdi banani hai 4 logo ke liye, chawal ghar me hai",
        "खिचड़ी बनानी है चार लोगों के लिए, चावल घर में है",
    ),
]

KEY_SLOTS = (
    "category",
    "budget",
    "colour",
    "material",
    "dish",
    "servings",
    "recipient",
    "symptom",
    "travel_mode",
    "origin",
    "destination",
    "bill_name",
    "reminder_title",
)


def classify(text):
    return asyncio.run(rules_classify(text))


def test_devanagari_hinglish_jaisa_samjhe():
    for hinglish, devanagari in PAIRS:
        left, right = classify(hinglish), classify(devanagari)
        assert (right.skill, right.intent) == (left.skill, left.intent), (
            devanagari,
            right.skill,
            right.intent,
            left.skill,
            left.intent,
        )
        for slot in KEY_SLOTS:
            assert getattr(right.slots, slot, None) == getattr(left.slots, slot, None), (
                devanagari,
                slot,
            )
        assert right.dangerous_action == left.dangerous_action, devanagari
        assert bool(right.clarification_question) == bool(left.clarification_question), devanagari


def test_devanagari_normalize_mukhya_shabd():
    assert normalize_hinglish("वाणी, काली घड़ी चाहिए") == "Vaani, kaali ghadi chahiye"
    assert "reminder" in normalize_hinglish("रिमाइंडर लगा दो")
    assert "biryani" in normalize_hinglish("बिरयानी बनानी है")
