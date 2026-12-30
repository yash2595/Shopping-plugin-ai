"""Brain ka khula jawab: hisaab, seema, tone aur imaandaari ke test."""

import re

import pytest
from pydantic import ValidationError

from shopping_ai.open_answer import (
    OpenAnswer,
    boundary_question,
    finalize_model_answer,
    fresh_info_question,
    guard_answer,
    rules_calculation,
    rules_open_answer,
)

BHAI = re.compile(r"\b(?:bhai|bhaiya|yaar)\b", re.IGNORECASE)


def test_percent_hisaab_step_ke_saath():
    answer = rules_open_answer("250 ka 18 percent kitna hoga")
    assert answer.kind == "calculation"
    assert "45" in answer.answer
    assert "250 x 18 / 100" in answer.answer


def test_guna_ghata_bhaag_hinglish_me():
    assert "540" in rules_open_answer("45 guna 12 kitna hota hai").answer
    assert "750" in rules_open_answer("1000 me se 250 ghatao").answer
    assert "50" in rules_open_answer("250 ko 5 se bhaag do").answer
    assert "500" in rules_open_answer("(200+50) guna 2").answer


def test_hisaab_na_ho_to_calculation_nahi_banta():
    assert rules_calculation("python me loop kaise chalta hai") is None
    assert rules_calculation("mera number 9876543210 hai") is None


def test_taaza_jaankari_invent_nahi_hoti():
    for question in (
        "aaj ka mausam kaisa hai",
        "petrol ka daam aaj kitna hai",
        "taaza khabar batao",
        "share ka price abhi kya hai",
    ):
        answer = rules_open_answer(question)
        assert answer.kind == "fresh_info_unavailable", question
        assert answer.needs_fresh_info is True
        assert not re.search(r"₹\s?\d", answer.answer), question


def test_medical_legal_pakki_salah_nahi():
    medical = rules_open_answer("bukhar ki dawai kitni mg khaun")
    assert medical.kind == "medical_legal_boundary"
    assert "doctor" in medical.answer
    assert medical.disclaimer
    legal = rules_open_answer("ye case main jeetunga kya, kya karun")
    assert legal.kind == "medical_legal_boundary"
    assert "vakil" in legal.answer


def test_aam_jaankari_guard_se_nahi_rukti():
    assert guard_answer("python me loop kaise chalta hai") is None
    assert guard_answer("photosynthesis kya hota hai samjhao") is None
    assert not fresh_info_question("mausam kyun badalta hai samjhao")
    assert boundary_question("bukhar kyun aata hai") is None


def test_bina_model_nakli_jawab_nahi():
    answer = rules_open_answer("python me loop kaise chalta hai")
    assert answer.kind == "model_not_configured"
    assert "model" in answer.answer
    assert "juda nahi" in answer.answer


def test_tone_bhai_yaar_jawab_me_kabhi_nahi():
    # Schema validator hi rokta hai, sirf prompt par bharosa nahi.
    with pytest.raises(ValidationError):
        OpenAnswer(answer="Samajh gaya bhai, ye raha jawab.")
    with pytest.raises(ValidationError):
        OpenAnswer(answer="Theek hai yaar, suno.")
    # Rules ke saare jawab bhi tone saaf rakhte hain.
    for question in (
        "250 ka 18 percent kitna hoga",
        "aaj ka mausam kaisa hai",
        "bukhar ki dawai kitni mg khaun",
        "python me loop kaise chalta hai",
    ):
        assert not BHAI.search(rules_open_answer(question).answer), question


def test_model_jawab_par_disclaimer_judta_hai():
    model = OpenAnswer(
        answer="Bukhar shareer ka sanket hota hai ki andar ladai chal rahi hai.",
        kind="explanation",
    )
    final = finalize_model_answer("bukhar kyun aata hai samjhao", model)
    assert final.disclaimer
    assert "doctor" in final.disclaimer
    legal = finalize_model_answer(
        "contract kya hota hai samjhao",
        OpenAnswer(answer="Contract do taraf ka samjhota hota hai.", kind="explanation"),
    )
    assert legal.disclaimer and "vakil" in legal.disclaimer
