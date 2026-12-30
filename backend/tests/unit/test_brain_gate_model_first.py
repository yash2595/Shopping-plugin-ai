"""Backend brain gate + model-first proof (fake provider).

Asli provider laga ho to continuation/calendar/travel bhi model se
samjhe jate hain; uljhan par jawab me sawaal jata hai, proposal nahi;
bina model/key ke brain_source + fallback_reason imaandaar hai.
Live Gemini/Ollama NOT VERIFIED hai.
"""

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from app.ai.brain_route import BrainStats, ModelBrainRouter
from app.schemas.brain import RouteResponse


def settings_stub(**updates):
    base = dict(
        ENV="test", AI_DEMO_MODE=True, AI_PROVIDER="mock",
        AI_RUNTIME_PROVIDER="mock", AI_RUNTIME_ENABLED=False,
        AI_CHAT_ENDPOINT="", AI_CHAT_MODEL="", AI_CHAT_API_KEY="",
        AI_LOCAL_ENDPOINT="http://127.0.0.1:11434/v1/chat/completions",
        AI_LOCAL_MODEL="llama3.2", AI_LOCAL_TIMEOUT_SECONDS=5,
        AI_LOCAL_FALLBACK="deterministic", GEMINI_API_KEY="",
        GEMINI_MODEL="gemini-2.5-flash", AI_CORE_TIMEOUT_SECONDS=5,
        AI_BRAIN_MAX_ATTEMPTS=2, AI_MAX_STEPS=8,
        AI_MAX_CONCURRENT_CALLS=8, MAX_AI_CALLS_PER_USER_PER_DAY=50,
        GLOBAL_AI_REQUESTS_PER_DAY=1000,
    )
    base.update(updates)
    return SimpleNamespace(**base)


class FakeDb:
    def commit(self):
        pass

    def rollback(self):
        pass


class FakeProvider:
    name = "fake_model"

    def __init__(self, intent):
        self.intent = intent
        self.calls = 0

    async def understand(self, message, *, active_flow=None, history=()):
        self.calls += 1
        return self.intent


def brain_intent(skill, name, **updates):
    from shopping_ai.brain import BrainIntent

    updates.setdefault("confidence", 0.9)
    updates.setdefault("understood", "Samajh gaya.")
    return BrainIntent(skill=skill, intent=name, **updates)


def router_with(provider, monkeypatch):
    from app.repositories import usage_repo

    monkeypatch.setattr(
        usage_repo.UsageRepository,
        "increment_and_get_count",
        lambda self, db, user_id, day, key: 1,
    )
    info = {"provider": "gemini_chat", "model": "fake", "is_mock": False,
            "is_real_model": True, "configured": True, "detail": "fake"}
    return ModelBrainRouter(
        settings_stub(), provider_factory=lambda: (provider, info),
        stats=BrainStats(),
    )


def route(router, message, active_flow=None, history=()):
    return asyncio.run(router.route(
        message, active_flow, user_id=uuid.uuid4(), db=FakeDb(),
        history=history,
    ))


def test_calendar_and_travel_are_model_first(monkeypatch):
    from shopping_ai.brain import BrainSlots

    provider = FakeProvider(brain_intent(
        "reminder", "reminder_create",
        slots=BrainSlots(reminder_title="gym",
                         remind_at="2026-12-27T09:00:00+05:30",
                         recurrence="none"),
        dangerous_action="create_reminder", requires_confirmation=True,
    ))
    result = route(router_with(provider, monkeypatch),
                   "kal subah 9 baje gym ki yaad dila do")
    assert provider.calls == 1
    assert result["brain_source"] == "model"
    assert result["dangerous_action"] == "create_reminder"

    provider = FakeProvider(brain_intent(
        "travel", "travel_search",
        slots=BrainSlots(travel_mode="train", origin="Delhi",
                         destination="Jaipur", travel_date="2026-12-27"),
        dangerous_action="create_travel_plan", requires_confirmation=True,
    ))
    result = route(router_with(provider, monkeypatch),
                   "Delhi se Jaipur kal train dikhao")
    assert provider.calls == 1
    assert result["brain_source"] == "model"


def test_low_confidence_model_answer_is_question_not_proposal(monkeypatch):
    from shopping_ai.brain import BrainSlots

    provider = FakeProvider(brain_intent(
        "email", "email_send", confidence=0.4,
        slots=BrainSlots(recipient="boss"),
        dangerous_action="send_email", requires_confirmation=True,
        understood="Email bhej raha hoon.",
    ))
    result = route(router_with(provider, monkeypatch), "boss ko mail bhej do")
    assert result["brain_source"] == "model"
    assert result["clarification_question"]
    assert result["dangerous_action"] is None
    assert result["requires_confirmation"] is False
    assert result["actions"] == []
    assert all(step["kind"] != "dangerous_proposal"
               for step in result["plan"]["steps"])
    # Schema par bhi gate pakka hai.
    parsed = RouteResponse.model_validate(result)
    assert parsed.dangerous_action is None
    assert parsed.clarification_question


def test_incomplete_model_proposal_asks(monkeypatch):
    provider = FakeProvider(brain_intent(
        "travel", "travel_search",
        dangerous_action="create_travel_plan", requires_confirmation=True,
    ))
    result = route(router_with(provider, monkeypatch),
                   "5000 ke andar flight dikhao")
    assert result["clarification_question"]
    assert result["dangerous_action"] is None


def test_no_model_demo_label_and_reason_honest():
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    result = route(router, "kal subah 9 baje gym ki yaad dila do")
    assert result["brain_source"] in {"rules_only", "deterministic_route"}
    assert result["fallback_reason"] == "MODEL_NOT_CONFIGURED"
    assert "model laga nahi" in result["reason"]
    continuation = route(router, "haan, ye wala", active_flow="shopping")
    assert continuation["brain_source"] == "backend_rules"
    assert continuation["fallback_reason"] == "MODEL_NOT_CONFIGURED"
    assert continuation["fallback_used"] is False


def test_unconfigured_provider_labelled_fallback_with_gate():
    settings = settings_stub(AI_PROVIDER="gemini", GEMINI_API_KEY="")
    router = ModelBrainRouter(settings, stats=BrainStats())
    result = route(router, "5000 ke andar flight")
    assert result["brain_source"] == "rules_fallback"
    assert result["fallback_reason"] == "PROVIDER_NOT_CONFIGURED"
    assert result["fallback_used"] is True
    assert result["clarification_question"]
    assert result["dangerous_action"] is None


def test_route_response_schema_gate_strips_proposal():
    parsed = RouteResponse.model_validate({
        "heard": "mail bhej do", "understood": "bhej raha",
        "route": "email", "intent": "email_send", "reason": "test",
        "confidence": 0.4, "brain_source": "model",
        "dangerous_action": "send_email", "requires_confirmation": True,
        "actions": [{"tool": "open_offer", "reference": "ordinal",
                     "ordinal": 1}],
        "alternatives": ["draft", "send"],
    })
    assert parsed.clarification_question
    assert parsed.dangerous_action is None
    assert parsed.requires_confirmation is False
    assert parsed.actions == []


def test_backend_rules_general_low_confidence_asks(monkeypatch):
    # Brain package uplabdh na ho wala raasta _backend_rules_result se
    # jata hai: kam confidence par panel/action nahi, sawaal jayega.
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    result = router._backend_rules_result(
        "kuch ajeeb sa hai",
        {"route": "general", "intent": "general_question",
         "understood": "Samajh gaya, aam baat lagti hai.",
         "reason": "Saaf shabd nahi mile.", "confidence": 0.5},
        None, fallback_reason="BRAIN_UNAVAILABLE",
    )
    assert result["clarification_question"]
    assert result["dangerous_action"] is None
    assert any(step["kind"] == "ask" for step in result["plan"]["steps"])


@pytest.mark.parametrize("message", ["seene me dard hai, saans nahi aa rahi"])
def test_emergency_gate_exempt_and_first(message, monkeypatch):
    provider = FakeProvider(brain_intent("shopping", "requirements"))
    result = route(router_with(provider, monkeypatch), message,
                   active_flow="shopping")
    assert provider.calls == 0
    assert result["route"] == "emergency"
    assert result["clarification_question"] is None
