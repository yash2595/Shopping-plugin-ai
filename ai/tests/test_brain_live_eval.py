"""Live eval harness: bina asli model ke score ka daava kabhi nahi."""

import asyncio
from datetime import UTC

import pytest

from shopping_ai.brain_eval import EvalCase, FakeConceptProvider
from shopping_ai.brain_live_eval import (
    LiveEvalNotConfigured,
    build_live_provider,
    run_live_eval,
)


def test_bina_model_live_eval_rukta_hai(monkeypatch):
    monkeypatch.delenv("BRAIN_EVAL_PROVIDER", raising=False)
    with pytest.raises(LiveEvalNotConfigured):
        build_live_provider()


def test_gemini_bina_key_rukta_hai(monkeypatch):
    monkeypatch.setenv("BRAIN_EVAL_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(LiveEvalNotConfigured, match="GEMINI_API_KEY"):
        build_live_provider()


def test_gemini_provider_banta_hai_bina_network(monkeypatch):
    # Nakli key sirf constructor jaanch ke liye; koi network call nahi hoti.
    monkeypatch.setenv("BRAIN_EVAL_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-not-a-real-key")
    monkeypatch.setenv("AI_MODEL", "gemini-2.5-flash")
    provider = build_live_provider()
    assert provider.name == "gemini"
    assert provider.config.model == "gemini-2.5-flash"


def test_today_payload_asia_kolkata():
    from datetime import datetime

    from shopping_ai.brain import BRAIN_SYSTEM_PROMPT, brain_today_payload

    payload = brain_today_payload(datetime(2026, 12, 28, 20, 0, tzinfo=UTC))
    assert payload == {
        "today": "2026-12-29",
        "weekday": "Tuesday",
        "timezone": "Asia/Kolkata",
    }
    assert "intent=requirements" in BRAIN_SYSTEM_PROMPT
    assert "skill=social" in BRAIN_SYSTEM_PROMPT


def test_harness_source_alag_ginta_hai():
    cases = (
        EvalCase(
            id="t1",
            category="emergency",
            message="seene me dard hai, ambulance bulao",
            expect={"skill": "emergency", "intent": "emergency"},
        ),
        EvalCase(
            id="t2",
            category="paraphrase",
            message="kala jute chahiye 1500 tak",
            expect={"skill": "shopping", "intent": "requirements"},
        ),
    )
    report = asyncio.run(run_live_eval(cases, FakeConceptProvider()))
    assert report["total"] == 2
    # Emergency deterministic hai, model score me nahi gina jata.
    assert report["model_cases"] == 1
    assert "failures" in report
