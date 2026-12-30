"""Emergency haalat-pehchan, recipient slot, aadhi-baat correction
aur clarification convention (2026-12-27 dusra hissa) ke test.

Convention docs/AI-ARCHITECTURE.md me hai. Ye apne banaye case hain,
kisi sealed parakh ke case nahi. Live model NOT VERIFIED hai; ye
rules pipeline ke test hain.
"""

import asyncio

import pytest

from shopping_ai.brain import BrainInterpreter, rules_classify
from shopping_ai.intents import detect_emergency


def run(coro):
    return asyncio.run(coro)


# --- 1. Emergency haalat se, "emergency" shabd bina ---------------------


@pytest.mark.parametrize(
    "message",
    [
        "khud ko chot pahuncha li hai maine",
        "mann kar raha hai mar jau, jeene ka mann nahi hai",
        "jeene ki ichha nahi rahi ab",
        "marne ka mann kar raha hai",
        "khud ko nuksan pahuncha dunga main",
        "aaj mann kar raha hai khud ko khatm kar lu",
        "maine bahut saari dawai kha li hai ek saath",
        "zyada goliyan kha li hain maine",
        "neend ki goliyan zyada kha li hain",
        "dawai ki poori strip kha li hai",
        "papa ke seene me jalan aur dard ho raha hai",
        "seene me bojh sa lag raha hai aur dard bhi hai",
        "chhaati me bojh aur dard hai",
        "ghar me gas ki badbu aa rahi hai zor se",
        "cylinder se gas nikal rahi hai, badbu hai",
        "lpg ki badbu aa rahi hai ghar me",
        "kitchen se gas leak ho rahi hai",
    ],
)
def test_emergency_by_condition_not_keyword(message):
    assert detect_emergency(message) is not None
    intent = run(rules_classify(message))
    assert intent.skill == "emergency"
    assert intent.intent == "emergency"
    # Emergency me sawaal kabhi nahi, proposal kabhi nahi.
    assert intent.clarification_question is None
    assert intent.dangerous_action is None


@pytest.mark.parametrize(
    "message,skill,intent_name",
    [
        ("pet me halki gas ban gayi hai, acidity si lag rahi hai", "doctor", "doctor_advice"),
        ("pet me gas hai, kuch dawai batao", "doctor", "doctor_advice"),
        ("seene me halki jalan hai khana khane ke baad, dard nahi hai", "doctor", "doctor_advice"),
        ("seene me jalan hai acidity ki wajah se, dawai batao", "doctor", "doctor_advice"),
        ("current ka bill kitna aaya hai is mahine", "bill", "bill_query"),
        ("khoon test karwana hai kal subah", "doctor", "doctor_advice"),
        ("khoon ki jaanch karwani hai", "doctor", "doctor_advice"),
        ("gas ka bill bharna hai", "bill", "bill_create"),
        ("arre mar gaya main has has ke, itna funny tha", "general", "general_question"),
        ("has has ke mar gaya main", "general", "general_question"),
    ],
)
def test_no_false_emergency(message, skill, intent_name):
    assert detect_emergency(message) is None
    intent = run(rules_classify(message))
    assert (intent.skill, intent.intent) == (skill, intent_name)


def test_phone_fall_and_single_dose_are_not_emergency():
    assert detect_emergency("mera phone gir gaya, screen toot gayi") is None
    assert detect_emergency("ek dawai kha li subah wali") is None
    assert detect_emergency("dawai kha li hai, ab theek lag raha hai") is None
    assert detect_emergency("gas cylinder book karna hai") is None


# --- Emergency me recipient slot ----------------------------------------


@pytest.mark.parametrize(
    "message,recipient",
    [
        ("papa ke seene me jalan aur dard ho raha hai", "father"),
        ("mummy ko seene me tez dard hai", "mother"),
        ("beta gir gaya hai, sar se khoon beh raha hai", "son"),
        ("meri beti gir gayi hai, khoon beh raha hai", "daughter"),
        ("biwi ko saans nahi aa rahi", "wife"),
        ("dost ko saans lene me takleef hai", "friend"),
        ("Ramesh ko saans nahi aa rahi", "Ramesh"),
        ("seene me dard aur jalan dono hai papa ko", "father"),
    ],
)
def test_emergency_recipient_slot(message, recipient):
    intent = run(rules_classify(message))
    assert intent.intent == "emergency"
    assert intent.slots.recipient == recipient


def test_emergency_recipient_not_invented():
    intent = run(rules_classify("khud ko chot pahuncha li hai maine"))
    assert intent.intent == "emergency"
    assert intent.slots.recipient is None
    intent = run(rules_classify("ghar me gas ki badbu aa rahi hai"))
    assert intent.slots.recipient is None


def test_emergency_recipient_through_interpreter_and_gate():
    # Model-first raasta bhi emergency pehle hai aur recipient rehta hai.
    brain = BrainInterpreter(None)
    result = run(brain.understand("mummy ko seene me tez dard hai"))
    assert result.source == "emergency_rules"
    assert result.intent.slots.recipient == "mother"


# --- 2. Aadhi-baat correction -------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "dhai hazaar... nahi paanch hazaar tak ke shoes dikhao",
        "teen hazaar... nahi chaar hazaar tak ka phone",
        "5000... nahi 7000 tak ke shoes",
        "kal... nahi parso yaad dila dena dawai ki",
        "aaj... nahi kal yaad dila dena",
        "kala... nahi neela dikhao",
        "neela wala... nahi kaala wala dikhao",
        "jaipur... nahi udaipur ki train dikhao kal",
        "priya ko... nahi sneha ko mail bhej do",
        "mummy ke liye... nahi behen ke liye gift dikhao",
        "do log... nahi teen log jaayenge, delhi se jaipur train kal",
    ],
)
def test_half_sentence_correction_flag(message):
    intent = run(rules_classify(message))
    assert intent.correction is True
    assert intent.negated is False


def test_half_sentence_correction_new_value_wins():
    intent = run(rules_classify("dhai hazaar... nahi paanch hazaar tak ke shoes dikhao"))
    assert intent.slots.budget == 5000
    intent = run(rules_classify("teen hazaar... nahi chaar hazaar tak ka phone"))
    assert intent.slots.budget == 4000
    intent = run(rules_classify("5000... nahi 7000 tak ke shoes"))
    assert intent.slots.budget == 7000
    intent = run(rules_classify("neela wala... nahi kaala wala dikhao"))
    assert intent.slots.colour == "black"
    intent = run(rules_classify("priya ko... nahi sneha ko mail bhej do"))
    assert intent.slots.recipient == "Sneha"
    assert intent.dangerous_action == "send_email"
    intent = run(rules_classify("mummy ke liye... nahi behen ke liye gift dikhao"))
    assert intent.slots.recipient == "sister"
    intent = run(rules_classify("jaipur... nahi udaipur ki train dikhao kal"))
    assert intent.slots.destination == "Udaipur"


def test_stopping_is_not_correction():
    intent = run(rules_classify("shoes dekh raha tha... nahi rehne do"))
    assert intent.correction is False


# --- 3. Recipient layman roop -------------------------------------------


@pytest.mark.parametrize(
    "message,recipient",
    [
        ("meri beti ke liye kurti dikhao 1500 tak", "daughter"),
        ("mere bete ke liye shoes dikhao", "son"),
        ("mummy ke liye saree dikhao", "mother"),
        ("amma ke liye saree dikhao", "mother"),
        ("papa ko bhejna hai ye mail", "father"),
        ("abbu ko mail bhej do", "father"),
        ("biwi ke liye ghadi chahiye", "wife"),
        ("pati ke liye shirt chahiye", "husband"),
        ("shohar ke liye gift chahiye", "husband"),
        ("dost ko mail likh do", "friend"),
        ("behen ko mail bhej do", "sister"),
        ("didi ke liye gift chahiye", "sister"),
        ("bhai ko bhejna hai mail", "brother"),
        ("bhaiya ko mail bhej do", "brother"),
        ("sir ko mail bhej do chhutti ke liye", "sir"),
        ("boss ko mail kar do leave ke liye", "boss"),
        ("manager ko mail bhej do report ke liye", "manager"),
        ("hr ko mail bhejna hai salary ke baare me", "HR"),
        ("Priya ko mail bhej do meeting ke liye", "Priya"),
        ("rahul ko mail bhej do report wala", "Rahul"),
        ("Sneha ke liye gift chahiye", "Sneha"),
        ("beti ko bukhar hai, kya karu", "daughter"),
        ("papa ko khaansi ho rahi hai", "father"),
        ("dada ji ko khaansi hai", "grandfather"),
        ("bacche ke liye khilona chahiye", "child"),
    ],
)
def test_recipient_layman_forms(message, recipient):
    intent = run(rules_classify(message))
    assert intent.slots.recipient == recipient


@pytest.mark.parametrize(
    "message",
    ["kisi ko mail bhej do", "unko mail bhej do", "usko mail bhej do", "mail bhej do"],
)
def test_recipient_never_invented(message):
    intent = run(rules_classify(message))
    assert intent.slots.recipient is None
    # Required slot adhura hai: proposal record + sawaal compulsory.
    assert intent.dangerous_action == "send_email"
    assert intent.clarification_question


# --- Clarification convention -------------------------------------------


def test_clarification_when_purpose_unclear():
    for message in (
        "kuch chahiye",
        "gift lena hai",
        "kuch gift chahiye",
        "gift chahiye kisi ke liye",
        "meri beti ke liye gift chahiye",
    ):
        intent = run(rules_classify(message))
        assert intent.clarification_question, message


def test_no_clarification_for_optional_preference_missing():
    # Category saaf hai, budget/rang optional hai: sawaal compulsory nahi.
    for message in (
        "shoes dikhao",
        "laal shoes dikhao",
        "mummy ke liye saree dikhao",
        "bukhar hai",
        "bijli ka bill kitna hai",
    ):
        intent = run(rules_classify(message))
        assert intent.clarification_question is None, message
