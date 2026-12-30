import pytest
from pydantic import ValidationError

from shopping_ai.brain import BrainIntent, brain_reply_text
from shopping_ai.learning import (
    FeedbackInput,
    feedback_eval_export,
    learning_signal,
)


def test_correct_feedback_positive_signal_and_eval_candidate():
    intent = BrainIntent(skill="shopping", intent="requirements")
    signal = learning_signal(
        FeedbackInput(
            verdict="correct",
            route="shopping",
            user_message="shoes dikhao 2000 tak",
            assistant_response="Samajh gaya",
        ),
        intent=intent,
    )
    assert signal.kind == "positive"
    assert signal.model_trained is False
    assert "train nahi" in signal.honest_note
    assert signal.eval_candidate is not None
    assert signal.eval_candidate.needs_review is False
    assert signal.eval_candidate.expect["intent"] == "requirements"
    assert signal.memory_preference is None


def test_incorrect_without_correction_or_reason_rejected_like_backend():
    with pytest.raises(ValidationError):
        FeedbackInput(verdict="incorrect", user_message="shoes dikhao")


def test_correction_signal_needs_review_and_never_claims_training():
    signal = learning_signal(
        FeedbackInput(
            verdict="incorrect",
            route="email",
            user_message="boss ko bhej do",
            correction="mera matlab draft banana tha, bhejna nahi tha",
        )
    )
    assert signal.kind == "correction"
    assert signal.model_trained is False
    assert signal.eval_candidate is not None
    assert signal.eval_candidate.needs_review is True
    assert signal.eval_candidate.expect is None  # free-text se expect guess nahi
    assert "draft" in signal.eval_candidate.correction_hint
    assert "train" in signal.reply


def test_reason_only_is_negative_without_memory_preference():
    signal = learning_signal(
        FeedbackInput(
            verdict="incorrect",
            route="shopping",
            user_message="ye wala dikhao",
            reason="galat product khola",
        )
    )
    assert signal.kind == "negative"
    assert signal.memory_preference is None
    assert signal.eval_candidate.source == "feedback_reason"


def test_explicit_preference_becomes_consent_proposal_not_saved():
    signal = learning_signal(
        FeedbackInput(
            verdict="incorrect",
            route="shopping",
            user_message="kala shoes dikhao",
            correction="mujhe neela rang pasand hai, wahi dikhaya karo",
        )
    )
    assert signal.memory_preference is not None
    assert signal.memory_preference.kind == "colour"
    assert signal.memory_preference.value == "neela"
    assert signal.memory_preference.consent_required is True
    assert signal.memory_preference.saved is False


def test_confirmation_preference_and_pii_masking():
    signal = learning_signal(
        FeedbackInput(
            verdict="incorrect",
            route="email",
            user_message="mera number 9876543210 hai, email bhej do",
            correction="bhejne se pehle hamesha poochho",
        )
    )
    assert signal.memory_preference.kind == "confirmation"
    assert "9876543210" not in signal.eval_candidate.message


def test_form_skill_maps_to_no_backend_route_but_skill_kept():
    signal = learning_signal(
        FeedbackInput(
            verdict="incorrect",
            skill="form",
            user_message="form bhar do",
            correction="submit nahi karna tha",
        )
    )
    assert signal.skill == "form"
    assert signal.backend_route is None


def test_export_format_aligned_with_backend():
    signal = learning_signal(
        FeedbackInput(
            verdict="incorrect",
            route="bill",
            user_message="bill kitna hai",
            reason="rakam galat batayi",
        )
    )
    export = feedback_eval_export((signal,))
    assert export["format"] == "saarthi-feedback-eval/v1"
    assert export["count"] == 1
    assert "train nahi" in export["note"]


def test_brain_reply_text_suna_samjha_bacha():
    intent = BrainIntent(
        skill="email",
        intent="email_send",
        dangerous_action="send_email",
        requires_confirmation=True,
        understood="Samajh gaya, email bhejna hai.",
    )
    reply = brain_reply_text(intent, heard="boss ko email bhej do")
    assert "Maine suna" in reply
    assert "haan ke baad" in reply
    assert "bhej diya" not in reply


def test_brain_reply_text_negated_and_clarification():
    negated = BrainIntent(
        skill="shopping",
        intent="add_to_cart",
        negated=True,
        understood="Samajh gaya, cart me nahi daalna hai.",
    )
    assert "nahi karunga" in brain_reply_text(negated)
    unclear = BrainIntent(
        skill="general",
        intent="unknown",
        understood="Ye saaf samajh nahi aaya.",
        clarification_question="Kis me help karun?",
    )
    assert "Kis me help karun?" in brain_reply_text(unclear)
