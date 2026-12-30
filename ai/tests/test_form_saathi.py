"""Form Saathi + Study: generic form, suna-confirm chakkar, PII mask.

Yash ka spec (2026-12-25): koi bhi form on-the-spot study ho, ek-ek
field poochha jaye, suna hua confirm ho tabhi bhara mane, correction par
wahi field dobara, submit sirf explicit kehne par taiyaar ho.
"""

import asyncio

import pytest

from shopping_ai.form_saathi import (
    form_reply,
    mask_pii_text,
    normalize_form_fields,
    start_form,
    template_fields,
    validate_value,
)
from shopping_ai.study import (
    StudyItem,
    StudyObservation,
    StudyPlan,
    StudySession,
    hinglish_label,
    hinglish_question,
    rules_study_plan,
    study_observation,
)

UNKNOWN_FORM = [
    {"label": "Father's Occupation", "required": True},
    {"label": "Permanent Address Line 2"},
    {"label": "Mobile Number", "required": True},
]


def test_unknown_labels_get_hinglish_questions():
    assert "pita ji" in hinglish_question(StudyItem(label="Father's Occupation"))
    question = hinglish_question(StudyItem(label="Permanent Address Line 2"))
    assert "sthayi" in question and "pata" in question
    assert hinglish_label("Annual Family Income").startswith("saal bhar ki")


def test_generic_form_order_required_first_optional_last():
    turn = start_form(UNKNOWN_FORM, title="Admission form")
    assert turn.phase == "asking"
    assert "pita ji kya kaam" in turn.spoken_text
    # Optional address line sabse aakhir me, mobile usse pehle.
    assert turn.state.order[-1] == "permanent_address_line_2"


def test_suna_confirm_chakkar_field_final_only_after_yes():
    turn = start_form(UNKNOWN_FORM)
    turn = form_reply(turn.state, "kisaan")
    assert turn.phase == "confirming"
    assert "Maine suna" in turn.spoken_text
    assert "kisaan" in turn.spoken_text
    # Confirm se pehle field bhara nahi mana gaya.
    assert turn.state.values == {}
    assert turn.state.confirmed == ()
    turn = form_reply(turn.state, "haan sahi hai")
    assert turn.phase == "asking"
    assert turn.state.values == {"father_s_occupation": "kisaan"}


def test_correction_stays_on_same_field():
    turn = start_form(UNKNOWN_FORM)
    turn = form_reply(turn.state, "kisaan")
    turn = form_reply(turn.state, "nahi")
    assert turn.phase == "asking"
    assert turn.current_field_id == "father_s_occupation"
    turn = form_reply(turn.state, "teacher")
    assert turn.phase == "confirming"
    assert "teacher" in turn.spoken_text
    turn = form_reply(turn.state, "nahi, dukaan chalate hain")
    assert turn.phase == "confirming"
    assert turn.current_field_id == "father_s_occupation"
    assert "dukaan" in turn.spoken_text


def test_skip_only_optional_required_cannot_skip():
    turn = start_form(UNKNOWN_FORM)
    turn = form_reply(turn.state, "skip")
    assert turn.phase == "asking"
    assert turn.current_field_id == "father_s_occupation"
    assert "zaroori" in turn.spoken_text
    turn = form_reply(turn.state, "kisaan")
    turn = form_reply(turn.state, "haan")
    turn = form_reply(turn.state, "9876543210")
    turn = form_reply(turn.state, "haan")
    # Ab optional address line: skip chalega, summary aayegi.
    assert turn.current_field_id == "permanent_address_line_2"
    turn = form_reply(turn.state, "chhod do")
    assert turn.phase == "summary"
    assert turn.ready_to_submit is False


def test_submit_only_after_explicit_phrase_and_never_by_module():
    turn = start_form([{"label": "Full Name", "required": True}])
    turn = form_reply(turn.state, "Rahul Sharma")
    turn = form_reply(turn.state, "haan")
    assert turn.phase == "summary"
    assert turn.ready_to_submit is False
    # Sirf "haan" submit ke liye kaafi nahi hai.
    turn = form_reply(turn.state, "haan")
    assert turn.phase == "summary"
    assert turn.ready_to_submit is False
    turn = form_reply(turn.state, "submit kar do")
    assert turn.phase == "ready_to_submit"
    assert turn.ready_to_submit is True
    assert "maine khud kuch nahi bheja" in turn.spoken_text


def test_summary_and_confirmation_mask_pii():
    turn = start_form(
        [
            {"label": "Mobile Number", "required": True},
            {"label": "Email", "required": True},
            {"label": "Aadhaar Number", "required": True},
        ]
    )
    turn = form_reply(turn.state, "9876543210")
    assert "9876543210" not in turn.spoken_text
    assert "XXXXXX3210" in turn.spoken_text
    turn = form_reply(turn.state, "haan")
    turn = form_reply(turn.state, "rahul.sharma@gmail.com")
    assert "rahul.sharma" not in turn.spoken_text
    turn = form_reply(turn.state, "haan")
    turn = form_reply(turn.state, "2345 6789 0123")
    assert "2345" not in turn.spoken_text
    assert "XXXX XXXX 0123" in turn.spoken_text
    turn = form_reply(turn.state, "haan")
    assert turn.phase == "summary"
    assert "9876543210" not in turn.spoken_text
    assert "rahul.sharma@gmail.com" not in turn.spoken_text
    masked = {line.field_id: line.masked_value for line in turn.summary}
    assert masked["mobile_number"] == "XXXXXX3210"
    assert masked["aadhaar_number"] == "XXXX XXXX 0123"


def test_mask_pii_text_helper():
    masked = mask_pii_text("call 9876543210 ya mail a.b@example.com, aadhaar 234567890123")
    assert "9876543210" not in masked
    assert "a.b@example.com" not in masked
    assert "234567890123" not in masked


def test_validation_mobile_email_date_pincode_select():
    fields = {
        f.field_id: f
        for f in normalize_form_fields(
            [
                {"label": "Mobile Number"},
                {"label": "Email"},
                {"label": "Date of Birth"},
                {"label": "Pin Code"},
                {"label": "Course", "options": ["B.Tech", "B.Sc"]},
            ]
        )
    }
    assert validate_value(fields["mobile_number"], "+91 98765 43210")[0] == "9876543210"
    assert validate_value(fields["mobile_number"], "12345")[1] is not None
    assert validate_value(fields["email"], "galat-email")[1] is not None
    assert validate_value(fields["date_of_birth"], "12 March 2005")[0] == "2005-03-12"
    assert validate_value(fields["date_of_birth"], "32/13/2005")[1] is not None
    assert validate_value(fields["pin_code"], "110001")[0] == "110001"
    assert validate_value(fields["pin_code"], "0123")[1] is not None
    assert validate_value(fields["course"], "b.tech")[0] == "B.Tech"
    assert validate_value(fields["course"], "MBBS")[1] is not None


def test_invalid_answer_reasks_same_field_with_error():
    turn = start_form([{"label": "Mobile Number", "required": True}])
    turn = form_reply(turn.state, "123")
    assert turn.phase == "asking"
    assert turn.error is not None
    assert turn.state.values == {}


def test_templates_are_examples_generic_path_works():
    for template in ("college", "sarkari", "general"):
        fields = template_fields(template)
        turn = start_form(template=template)
        assert turn.phase == "asking"
        assert len(turn.state.fields) == len(fields)
    with pytest.raises(ValueError):
        start_form()
    with pytest.raises(ValueError):
        normalize_form_fields([{"required": True}])  # label bina invent nahi


def test_summary_field_reopen_by_name():
    turn = start_form(
        [{"label": "Full Name", "required": True}, {"label": "City", "required": True}]
    )
    for answer in ("Rahul", "haan", "Delhi", "haan"):
        turn = form_reply(turn.state, answer)
    assert turn.phase == "summary"
    turn = form_reply(turn.state, "city badalna hai")
    assert turn.phase == "asking"
    assert turn.current_field_id == "city"
    assert "city" not in turn.state.values


def test_stop_never_submits():
    turn = start_form(UNKNOWN_FORM)
    turn = form_reply(turn.state, "ruko")
    assert turn.phase == "stopped"
    assert turn.ready_to_submit is False


# --- Study dhaancha ----------------------------------------------------------


def observation():
    return StudyObservation(
        title="Scholarship form",
        kind="form",
        items=(
            StudyItem(label="Father's Occupation", required=True),
            StudyItem(label="Permanent Address Line 2"),
            StudyItem(label="Mobile Number", required=True),
        ),
    )


def test_study_rules_plan_grounded_and_labelled():
    plan = rules_study_plan(observation())
    assert plan.source == "rules_only"
    assert plan.fallback_used is False
    assert [step.item_label for step in plan.steps][-1] == "Permanent Address Line 2"
    assert any("train nahi hua" in item for item in plan.limitations)
    assert "pita ji" in plan.steps[0].hinglish_prompt


def test_study_session_act_verify_remember_cycle():
    session = StudySession(plan=rules_study_plan(observation())).begin_act()
    assert session.phase == "act"
    first = session.current_order
    session = session.record_feedback("corrected", note="galat suna")
    assert session.current_order == first  # correction par wahi step
    session = session.record_feedback("confirmed")
    assert session.current_order != first
    # Yaad sirf consent par, sirf confirmed step ki.
    assert session.remember(consent=False) == ()
    notes = session.remember(consent=True)
    assert len(notes) == 1 and "Father's Occupation" in notes[0]


class _InventingProvider:
    name = "inventing"

    async def study(self, obs):
        return StudyPlan(
            understood="Samajh gaya",
            source="model",
            steps=(),
            spoken_text="Samajh gaya",
        )


class _GoodProvider:
    name = "good"

    async def study(self, obs):
        plan = rules_study_plan(obs)
        return plan.model_copy(update={"source": "model"})


def test_study_model_primary_and_invented_plan_falls_back_labelled():
    good = asyncio.run(study_observation(observation(), _GoodProvider()))
    assert good.source == "model"
    assert good.fallback_used is False

    class _BadLabelProvider:
        name = "bad"

        async def study(self, obs):
            plan = rules_study_plan(obs)
            steps = (
                plan.steps[0].model_copy(update={"item_label": "Invented Field"}),
                *plan.steps[1:],
            )
            return plan.model_copy(update={"source": "model", "steps": steps})

    fallback = asyncio.run(study_observation(observation(), _BadLabelProvider()))
    assert fallback.source == "rules_fallback"
    assert fallback.fallback_used is True
    assert fallback.fallback_reason

    rules_only = asyncio.run(study_observation(observation()))
    assert rules_only.source == "rules_only"
