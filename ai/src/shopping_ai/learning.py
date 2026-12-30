"""Feedback se seekhne ka chakkar — ai level par, imaandaari ke saath.

Backend contract (``backend/app/schemas/feedback.py``, wahan edit nahi
hota): ``verdict`` correct/incorrect, ``route`` shopping/email/doctor/
reminder/bill/travel/emergency/general, ``user_message``,
``assistant_response``, ``correction``, ``reason``; incorrect par
correction ya reason zaroori. Export format ``saarthi-feedback-eval/v1``.

Ye module usi contract ko ai side par structured learning signal me
badalta hai:

- sahi (correct) -> positive signal + eval candidate (jo intent asal me
  tha, wahi expect; pasand invent nahi hoti).
- galat + correction -> correction signal + eval candidate jo review
  maangta hai (correction free-text hai, usse expect auto-guess nahi
  hota) + agar correction me saaf pasand boli gayi ho to memory
  preference *proposal* (consent ke bina save kabhi nahi).
- galat + sirf reason -> negative signal + review-wala eval candidate,
  memory preference nahi.

IMAANDAAR SEEMA: isse koi model train nahi hota. ``model_trained``
hamesha False hai aur note me saaf likha hai. Seekhna matlab: eval set
badhta hai taaki galti dobara pakdi jaye, aur pasand consent se yaad
banti hai. Text PII-masked rakha jata hai (form_saathi ka mask).
"""

import hashlib
import re
from typing import Literal

from pydantic import Field, model_validator

from shopping_ai.brain import BrainIntent
from shopping_ai.form_saathi import mask_pii_text
from shopping_ai.models import Contract

# Backend BrainRoute ke saath aligned. Form/social backend route me nahi
# hain, isliye unka backend_route None rahega; skill yahan poora rehta hai.
BackendRoute = Literal[
    "shopping",
    "email",
    "doctor",
    "reminder",
    "bill",
    "travel",
    "emergency",
    "general",
]
_BACKEND_ROUTES = {
    "shopping",
    "email",
    "doctor",
    "reminder",
    "bill",
    "travel",
    "emergency",
    "general",
}


class FeedbackInput(Contract):
    """Backend FeedbackCreate ka ai-side roop (wahi fields, wahi seema)."""

    verdict: Literal["correct", "incorrect"]
    route: BackendRoute | None = None
    skill: str | None = Field(default=None, max_length=40)
    user_message: str | None = Field(default=None, max_length=2000)
    assistant_response: str | None = Field(default=None, max_length=4000)
    correction: str | None = Field(default=None, max_length=2000)
    reason: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def incorrect_needs_detail(self):
        if self.verdict == "incorrect" and not (
            (self.correction and self.correction.strip()) or (self.reason and self.reason.strip())
        ):
            raise ValueError("incorrect feedback me correction ya reason zaroor do")
        return self


class EvalCandidate(Contract):
    """Eval set me judne layak case. Review ke bina seedha set me nahi."""

    case_id: str
    category: str = "feedback"
    message: str
    expect: dict | None = None
    correction_hint: str | None = None
    needs_review: bool = True
    source: Literal["feedback_correct", "feedback_correction", "feedback_reason"]


class MemoryPreferenceProposal(Contract):
    """Pasand ka proposal. Consent ke bina yaad kabhi save nahi hoti."""

    kind: Literal["colour", "budget", "confirmation", "language", "brand"]
    value: str = Field(min_length=1, max_length=200)
    consent_required: Literal[True] = True
    saved: Literal[False] = False
    note: str = "Ye sirf proposal hai. Tumhari saaf haan ke bina kuch yaad save nahi hoga."


class LearningSignal(Contract):
    kind: Literal["positive", "negative", "correction"]
    verdict: Literal["correct", "incorrect"]
    skill: str | None = None
    backend_route: BackendRoute | None = None
    eval_candidate: EvalCandidate | None = None
    memory_preference: MemoryPreferenceProposal | None = None
    model_trained: Literal[False] = False
    honest_note: str = (
        "Feedback note kar liya. Isse koi model train nahi hua hai; ye eval "
        "set aur (tumhari haan par) yaad ke kaam aayega, taaki ye galti "
        "dobara pakdi ja sake."
    )
    reply: str


_PREFERENCE_PATTERNS = (
    (
        "colour",
        r"\b(kala|neela|safed|laal|hara|black|blue|white|red|green)\b"
        r"[^.]{0,20}?\b(pasand|hi chahiye|rakha karo)\b",
    ),
    ("budget", r"\bbudget\s+(\d[\d,]*)\s*(?:tak\s+)?(?:rakha karo|hi rakho|se upar nahi)\b"),
    ("confirmation", r"\b(bhejne|book|order|payment)\s+se\s+pehle\s+hamesha\s+poochh\w*\b"),
    ("language", r"\b(hinglish|hindi|english)\s+me(?:in)?\s+hi\s+(?:baat|bolo|jawab)\b"),
    ("brand", r"\b(nike|puma|samsung|apple|sony|boat)\b[^.]{0,20}?\b(pasand|hi chahiye)\b"),
)


def _preference_from(text: str | None) -> MemoryPreferenceProposal | None:
    """Sirf saaf boli gayi pasand. Andaza lagakar pasand invent nahi."""
    if not text:
        return None
    lowered = " ".join(text.casefold().split())
    for kind, pattern in _PREFERENCE_PATTERNS:
        match = re.search(pattern, lowered)
        if match:
            value = match.group(1) if match.groups() else match.group()
            return MemoryPreferenceProposal(kind=kind, value=value)  # type: ignore[arg-type]
    return None


def _case_id(message: str) -> str:
    digest = hashlib.sha256(message.encode("utf-8")).hexdigest()[:10]
    return f"feedback-{digest}"


def learning_signal(
    feedback: FeedbackInput,
    *,
    intent: BrainIntent | None = None,
) -> LearningSignal:
    """Feedback ko structured signal me badlo. Kuch save/train nahi hota."""
    skill = feedback.skill or (intent.skill if intent else feedback.route)
    backend_route = skill if skill in _BACKEND_ROUTES else feedback.route
    message = mask_pii_text((feedback.user_message or "").strip())
    correction = mask_pii_text((feedback.correction or "").strip()) or None

    if feedback.verdict == "correct":
        candidate = None
        if message and intent is not None:
            candidate = EvalCandidate(
                case_id=_case_id(message),
                message=message,
                expect={
                    "skill": intent.skill,
                    "intent": intent.intent,
                    "slots": {},
                    "dangerous_action": intent.dangerous_action,
                    "correction": intent.correction,
                    "negated": intent.negated,
                },
                needs_review=False,
                source="feedback_correct",
            )
        return LearningSignal(
            kind="positive",
            verdict="correct",
            skill=skill,
            backend_route=backend_route,  # type: ignore[arg-type]
            eval_candidate=candidate,
            reply="Shukriya dost, sahi tha ye note kar liya. Aise hi batate rehna.",
        )

    kind = "correction" if correction else "negative"
    candidate = None
    if message:
        candidate = EvalCandidate(
            case_id=_case_id(message),
            message=message,
            expect=None,
            correction_hint=correction or mask_pii_text((feedback.reason or "").strip()),
            needs_review=True,
            source="feedback_correction" if correction else "feedback_reason",
        )
    return LearningSignal(
        kind=kind,  # type: ignore[arg-type]
        verdict="incorrect",
        skill=skill,
        backend_route=backend_route,  # type: ignore[arg-type]
        eval_candidate=candidate,
        memory_preference=_preference_from(correction),
        reply=(
            "Samajh gaya, ye galat tha — maafi dost. Tumhari correction note "
            "kar li hai taaki dobara ye galti pakdi ja sake. Abhi kuch train "
            "ya save nahi hua hai."
        ),
    )


def feedback_eval_export(signals: tuple[LearningSignal, ...]) -> dict:
    """Backend export format ke saath aligned ai-side eval candidate list."""
    items = [
        signal.eval_candidate.model_dump()
        for signal in signals
        if signal.eval_candidate is not None
    ]
    return {
        "format": "saarthi-feedback-eval/v1",
        "note": "Ye sirf eval set ke liye export hai. Isse koi model train nahi hua hai.",
        "count": len(items),
        "items": items,
    }
