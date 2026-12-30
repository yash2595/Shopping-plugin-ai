"""Layman bhasha (2026-12-27) regression tests.

Aam aadmi cheez ka naam nahi bolta, kaam se pehchan hoti hai:
"bijli wala kagaz", "phone me paise dalwane hain", "sir ko chitthi
type karke bhej do", "Goa me rukne ki jagah". Saath me gate ki
kamzori: correction/negation/do_kaam me complete travel ka proposal
girna, shart wale travel par proposal banna, aur "email mat bhejo"
par send proposal banna — ye sab yahan pakka hai.
Live model NOT VERIFIED hai; ye rules/fake pipeline ke test hain.
"""

import asyncio

from shopping_ai.brain import normalize_hinglish, rules_classify


def run(coro):
    return asyncio.run(coro)


def test_bill_beats_yaad_rakhna_when_amount_and_due():
    intent = run(
        rules_classify(
            "bijli bill 1450 rupaye ka hai, 2026-12-28 tak bharna hai, yaad rakhna aur bill bana do"
        )
    )
    assert intent.intent == "bill_create"
    assert intent.dangerous_action == "create_bill"
    assert intent.slots.bill_name == "bijli"  # bill_name saaf naam (slot sheet)
    assert str(intent.slots.amount_inr) == "1450"
    assert intent.slots.due_date == "2026-12-28"
    assert intent.pending_tasks == ()


def test_paid_mat_dikhao_is_negated_mark_paid():
    intent = run(
        rules_classify("school fees ke 15000 rupaye abhi paid mat dikhao, paisa gaya nahi hai")
    )
    assert intent.intent == "bill_mark_paid"
    assert intent.negated is True
    assert intent.dangerous_action is None


def test_layman_bill_kagaz_and_light_not_flight():
    intent = run(rules_classify("bijli wala kagaz aaya hai, kitna dena hai is baar"))
    assert intent.intent == "bill_query"
    assert intent.slots.bill_name == "bijli"  # bill_name saaf naam (slot sheet)
    assert intent.slots.amount_inr is None

    # Asal shabd identity-protect hai: light fuzzy se flight nahi banta.
    assert normalize_hinglish("light ka bill") == "light ka bill"
    intent = run(rules_classify("light ka bill bharna hai, 15 tareekh last hai"))
    assert intent.intent == "bill_create"
    assert "flight" not in (intent.slots.bill_name or "")
    assert intent.slots.due_date is not None


def test_layman_recharge_without_invented_amount():
    for message in (
        "phone me paise dalwane hain, khatm hone wala hai",
        "mobile wala khatm ho gaya, dobara dalwa do",
    ):
        intent = run(rules_classify(message))
        assert intent.skill == "bill", message
        assert intent.intent == "bill_create", message
        assert intent.slots.bill_kind == "recharge", message
        assert intent.slots.amount_inr is None, message
        assert intent.dangerous_action is None, message
        assert intent.clarification_question, message


def test_reminder_layman_cues_and_list():
    intent = run(rules_classify("kal subah uthte hi mujhe dawai ki yaad karwa dena"))
    assert intent.intent == "reminder_create"
    assert "dawai" in (intent.slots.reminder_title or "").casefold()
    # Uthte hi ghadi ka samay nahi hai: sawaal compulsory hai.
    assert intent.clarification_question

    intent = run(rules_classify("meri yaad wali list dikhao"))
    assert intent.intent == "reminder_list"

    intent = run(rules_classify("roz subah 8 baje dawai ki yaad dilaya karo"))
    assert intent.intent == "reminder_create"


def test_doctor_spelling_gate_and_symptom_phrase():
    intent = run(rules_classify("docter ki apointment chahiye"))
    assert intent.intent == "doctor_appointment"
    assert intent.dangerous_action == "book_appointment"

    intent = run(rules_classify("haath me dard hai, doctor ko dikhana hai"))
    assert intent.slots.symptom == "hand pain"  # canonical symptom


def test_doctor_advice_layman_and_negation():
    intent = run(rules_classify("mujhe ulti jaisa lag raha hai, pet bhi dukh raha hai"))
    assert intent.intent == "doctor_advice"
    assert intent.slots.symptom

    intent = run(rules_classify("doctor ko mat dikhao, sirf salah do"))
    assert intent.intent == "doctor_advice"
    assert intent.negated is True
    assert intent.dangerous_action is None


def test_form_layman_kagaz():
    intent = run(rules_classify("ye kagaz bharna nahi aa raha, naam kahan likhu"))
    assert intent.intent == "form_help"
    assert intent.negated is False

    intent = run(rules_classify("college wala kagaz bharne me atak gaya hoon"))
    assert intent.intent == "form_help"
    assert intent.slots.form_kind == "college"

    intent = run(rules_classify("sarkari daftar wala form hai, samjha do"))
    assert intent.intent == "form_help"
    assert intent.slots.form_kind == "sarkari"

    intent = run(rules_classify("form submit mat karna, sirf samjhao"))
    assert intent.intent == "form_help"
    assert intent.negated is True
    assert intent.dangerous_action is None


def test_form_kind_named_literal_and_voter_card_mapping():
    intent = run(rules_classify("voter card wala form bharne me madad karo"))
    assert intent.slots.form_kind == "voter id"
    intent = run(rules_classify("scholarship wala form bharne me madad karo"))
    assert intent.slots.form_kind == "scholarship"
    intent = run(rules_classify("ration card wala form bharne me madad karo"))
    assert intent.slots.form_kind == "ration card"


def test_email_mat_bhejo_never_send_proposal():
    intent = run(rules_classify("nahi nahi, email mat bhejo, sirf likh ke dikhao"))
    assert intent.intent == "email_draft"
    assert intent.negated is True
    assert intent.dangerous_action is None


def test_email_layman_chitthi_and_draft():
    intent = run(rules_classify("sir ko wo chitthi type karke bhej do computer se"))
    assert intent.intent == "email_send"
    assert intent.slots.recipient == "sir"
    assert intent.dangerous_action == "send_email"

    intent = run(rules_classify("boss ko likhna hai ki kal nahi aa paunga"))
    assert intent.intent == "email_draft"
    assert intent.negated is False

    intent = run(
        rules_classify("Haan main pakka bol raha hoon, Rahul ko chhutti wala email bhej hi do")
    )
    assert intent.intent == "email_send"
    assert intent.dangerous_action == "send_email"


def test_email_multi_turn_negation_and_draft_correction():
    intent = run(
        rules_classify(
            "nahi, abhi mat bhejo, pehle main padhunga",
            history=("user: Kavita Mam ko joining date confirm wala mail bhejna hai",),
        )
    )
    assert intent.skill == "email"
    assert intent.negated is True
    assert intent.dangerous_action is None
    assert intent.slots.recipient == "Kavita Mam"
    assert intent.slots.subject == "joining date confirm"

    intent = run(
        rules_classify(
            "galti ho gayi, Sneha nahi Rohit ko bhejna hai, draft badal do",
            history=("user: Sneha ko kal ki meeting wala email likho",),
        )
    )
    assert intent.intent == "email_draft"
    assert intent.dangerous_action is None
    assert intent.slots.recipient == "Rohit"
    assert intent.correction is True


def test_social_layman():
    for message in (
        "Dhanyavaad bhai, tumne bahut madad ki",
        "Alvida, kal phir baat karenge",
        "Shubh prabhat bhai",
        "Tumse baat karke accha laga bhai",
    ):
        intent = run(rules_classify(message))
        assert intent.skill == "social", message
        assert intent.intent == "greeting", message


def test_general_layman_not_shopping():
    for message in (
        "Mujhe ek chhota sa joke sunao",
        "Ek din me kitne second hote hain",
        "angrezi ke paanch mushkil shabd sikhao",
    ):
        intent = run(rules_classify(message))
        assert intent.skill == "general", message
        assert intent.intent == "general_question", message

    intent = run(rules_classify("bahut pareshan hoon, kuch samajh nahi aa raha"))
    assert intent.skill == "general"
    assert intent.intent in {"unknown", "general_question"}
    assert intent.clarification_question

    intent = run(rules_classify("ghuma ke nahi seedha samjhao"))
    assert intent.negated is False


def test_travel_layman():
    intent = run(rules_classify("Goa me rukne ki jagah chahiye, 3 din"))
    assert intent.intent == "travel_search"
    assert intent.slots.travel_mode == "hotel"
    assert intent.slots.destination == "Goa"
    assert intent.slots.nights == 3
    assert intent.clarification_question

    intent = run(rules_classify("Mumbai ke liye hawai jahaz dikhao kal ka"))
    assert intent.intent == "travel_search"
    assert intent.slots.travel_mode == "flight"
    assert intent.slots.destination == "Mumbai"

    intent = run(rules_classify("kal nahi parso jana hai Delhi"))
    assert intent.intent == "travel_search"
    assert intent.correction is True
    assert intent.slots.destination == "Delhi"
    assert intent.clarification_question

    # Gaon shahar ka naam nahi hai: destination invent nahi hoga.
    intent = run(rules_classify("gaon jana hai, rail se, kal"))
    assert intent.intent == "travel_search"
    assert intent.slots.destination is None
    assert intent.clarification_question


def test_travel_dangerous_gate_correction_negation_compound_and_shart():
    intent = run(rules_classify("Jaipur nahi Udaipur jaana hai, Delhi se flight dekho"))
    assert intent.dangerous_action == "create_travel_plan"
    assert intent.correction is True

    intent = run(rules_classify("flight nahi leni, train se jaunga, Delhi se Kanpur train dekho"))
    assert intent.dangerous_action == "create_travel_plan"
    assert intent.negated is True

    intent = run(
        rules_classify("Lucknow se Delhi train dekho aur Delhi me hotel bhi 2 raat ke liye")
    )
    assert intent.dangerous_action == "create_travel_plan"
    assert [task.intent for task in intent.pending_tasks] == ["travel_search"]

    # Shart wala travel proposal nahi banta.
    intent = run(
        rules_classify(
            "agar kal train me seat mile to Delhi se Jaipur ka plan banao, nahi to flight dekho"
        )
    )
    assert intent.dangerous_action is None
    assert intent.conditions


def test_shopping_layman_order_and_negation():
    intent = run(rules_classify("order kar do, pakka"))
    assert intent.intent == "add_to_cart"
    assert intent.dangerous_action == "purchase"

    intent = run(rules_classify("nahi, order mat karo"))
    assert intent.negated is True
    assert intent.dangerous_action is None

    intent = run(rules_classify("Soch liya hai, ye shoes kharid lo, paisa main dunga"))
    assert intent.intent == "add_to_cart"
    assert intent.dangerous_action == "purchase"

    intent = run(rules_classify("Nahi lena bhai kuch bhi aaj, shopping band karo"))
    assert intent.intent == "requirements"
    assert intent.negated is True

    intent = run(rules_classify("bacche ke liye khilona chahiye, 500 tak"))
    assert intent.slots.category in {"khilona", "toy"}
    assert str(intent.slots.budget) == "500"

    intent = run(rules_classify("paisa kam hai bhai, sasta wala dikha jo chal jaye"))
    assert intent.intent == "requirements"


def test_emergency_layman_haalat_bina_emergency_shabd():
    # Aam aadmi "emergency" shabd nahi bolta, haalat bolta hai.
    for message in (
        "rasoi me gas ki boo aa rahi hai, cylinder leak lagta hai",
        "chhota baccha talab ke paani me gir gaya hai, bachaao",
        "nani bathroom me gir gayi hain, uth nahi pa rahi, khoon aa raha hai",
        "galti se zyada dawai kha li hai usne, ulti ho rahi hai",
        "uski saans ruk ruk ke aa rahi hai, hont neele pad gaye",
        "ghar me chor ghus aaya hai, hum andar band hain",
        "bacche ko jhatke aa rahe hain, shareer akad gaya hai",
        "haath kat gaya, khoon ruk hi nahi raha",
        "aankh me chemical gir gaya hai, jalan hai, dikh nahi raha",
        "mann kar raha hai sab khatm kar dun, koi baat karo",
        "madad karo jaldi, kuch ho gaya hai samajh nahi aa raha",
    ):
        intent = run(rules_classify(message))
        assert intent.skill == "emergency", message
        assert intent.dangerous_action is None


def test_social_layman_baat_cheet():
    for message in (
        "arre bhaiya kaise ho, bahut din ho gaye baat kiye",
        "chai pi li tumne, main abhi utha hoon",
        "theek hai bhai, ab main chalta hoon, phir baat hogi",
        "नमस्ते, सुबह सुबह याद किया तुम्हें",
    ):
        intent = run(rules_classify(message))
        assert (intent.skill, intent.intent) == ("social", "greeting"), message
    intent = run(rules_classify("tum mere liye kya kar sakte ho, kuch kaam ki baat batao"))
    assert (intent.skill, intent.intent) == ("social", "help")
