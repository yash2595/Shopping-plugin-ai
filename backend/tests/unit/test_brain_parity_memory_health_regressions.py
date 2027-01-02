"""Live audit backend/AI fix regressions.

1. Memory consent band par brain "maine yaad rakh liya" bolta tha
   jabki captured=[] — jawab ab sach bolta hai.
2. Shortcut/scheduled/buyer-guide/grocery-list sahi route/intent/
   slots par aate hain, confirmation gate bana rehta hai.
4. Feedback route enum + DB constraint me buyer_guide hai, pasand
   save hogi.
5. live_provider_verified hardcoded False nahi hai: asal model
   ki safal call ke baad hi True hota hai.
"""

import asyncio
import uuid
from types import SimpleNamespace

from app.ai.brain_route import BrainStats, ModelBrainRouter, brain_health
from app.schemas.brain import RouteResponse
from app.schemas.feedback import FeedbackCreate


def settings_stub(**updates):
    base = dict(
        ENV="test",
        AI_DEMO_MODE=True,
        AI_PROVIDER="mock",
        AI_RUNTIME_PROVIDER="mock",
        AI_RUNTIME_ENABLED=False,
        AI_CHAT_ENDPOINT="",
        AI_CHAT_MODEL="",
        AI_CHAT_API_KEY="",
        AI_LOCAL_ENDPOINT="http://127.0.0.1:11434/v1/chat/completions",
        AI_LOCAL_MODEL="llama3.2",
        AI_LOCAL_TIMEOUT_SECONDS=5,
        AI_LOCAL_FALLBACK="deterministic",
        GEMINI_API_KEY="",
        GEMINI_MODEL="gemini-2.5-flash",
        AI_CORE_TIMEOUT_SECONDS=5,
        AI_BRAIN_MAX_ATTEMPTS=2,
        AI_MAX_STEPS=8,
        AI_MAX_CONCURRENT_CALLS=8,
        MAX_AI_CALLS_PER_USER_PER_DAY=50,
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


def router_with(provider, *, stats=None, memory_service=None):
    info = {
        "provider": "gemini_chat",
        "model": "fake",
        "is_mock": False,
        "is_real_model": True,
        "configured": True,
        "detail": "fake",
    }
    return ModelBrainRouter(
        settings_stub(),
        provider_factory=lambda: (provider, info),
        stats=stats or BrainStats(),
        memory_service=memory_service,
    )


def patch_admission(monkeypatch):
    from app.repositories import usage_repo

    monkeypatch.setattr(
        usage_repo.UsageRepository,
        "increment_and_get_count",
        lambda self, db, user_id, day, key: 1,
    )


def brain_intent(skill, name, understood, **updates):
    from shopping_ai.brain import BrainIntent

    return BrainIntent(
        skill=skill, intent=name, confidence=0.9,
        understood=understood, **updates,
    )


# --- 1. Memory consent band: jhootha daava kabhi nahi -----------------


class FakeMemoryService:
    def __init__(self, capture):
        self.capture = capture

    def build_context(self, db, user, query="", limit=8):
        return {"context_text": "", "items": []}

    def capture_from_message(self, db, user, message):
        return dict(self.capture)


def test_consent_band_par_yaad_rakh_liya_jhooth_nahi(monkeypatch):
    patch_admission(monkeypatch)
    provider = FakeProvider(
        brain_intent(
            "general",
            "general_question",
            "Maine yaad rakh liya, tumhara naam Yash hai.",
        )
    )
    memory = FakeMemoryService(
        {
            "memory_enabled": False,
            "consent_asked": True,
            "command": "remember",
            "captured": [],
            "forgotten": [],
            "forgotten_all": False,
            "summary_updated": False,
            "note": "Izaazat band hai, kuch store nahi kiya.",
        }
    )
    user = SimpleNamespace(id=uuid.uuid4())
    result = asyncio.run(
        router_with(provider, memory_service=memory).route(
            "yaad rakho mera naam Yash hai", user=user, db=FakeDb()
        )
    )
    assert result["memory_capture"]["captured"] == []
    combined = " ".join(
        str(result.get(key) or "")
        for key in ("understood", "answer", "reason")
    ) + " " + " ".join(
        str(value or "") for value in (result.get("white_box") or {}).values()
    )
    assert "yaad rakh liya" not in combined.casefold()
    assert "izaazat band hai" in result["understood"]
    assert "yaad nahi rakha" in result["understood"]
    assert "on kar do" in result["understood"]
    assert "izaazat band hai" in result["memory_capture"]["note"]


def test_consent_on_aur_captured_ho_to_daava_sach_rehta_hai(monkeypatch):
    patch_admission(monkeypatch)
    provider = FakeProvider(
        brain_intent(
            "general",
            "general_question",
            "Maine yaad rakh liya, tumhara naam Yash hai.",
        )
    )
    memory = FakeMemoryService(
        {
            "memory_enabled": True,
            "consent_asked": True,
            "command": "remember",
            "captured": [
                {"kind": "preference", "key": "naam", "value": "Yash",
                 "created": True}
            ],
            "forgotten": [],
            "forgotten_all": False,
            "summary_updated": False,
            "note": "Yaad rakh liya: aapka naam Yash.",
        }
    )
    user = SimpleNamespace(id=uuid.uuid4())
    result = asyncio.run(
        router_with(provider, memory_service=memory).route(
            "yaad rakho mera naam Yash hai", user=user, db=FakeDb()
        )
    )
    assert result["memory_capture"]["captured"]
    assert "yaad rakh liya" in result["understood"].casefold()


# --- 2/3. Parity route/intent/slots, confirmation gate ----------------


def demo_route(message):
    result = asyncio.run(
        ModelBrainRouter(settings_stub(), stats=BrainStats()).route(message)
    )
    # Response schema bhi pass ho: route enum/slots asal contract hai.
    RouteResponse(**result)
    return result


def test_shortcut_route_general_reminder_nahi():
    result = demo_route("shortcut banao")
    assert (result["route"], result["intent"]) == ("shortcut", "shortcut_create")
    assert result["clarification_question"]
    # Adhura kaam gate par ruka hai, proposal aage nahi badha.
    assert result["dangerous_action"] is None
    assert result["requires_confirmation"] is False

    result = demo_route("mera subah wala kaam chalao")
    assert (result["route"], result["intent"]) == ("shortcut", "shortcut_run")
    assert result["slots"]["shortcut_phrase"] == "mera subah wala kaam chalao"
    assert result["clarification_question"] is None
    assert result["dangerous_action"] == "run_shortcut"
    assert result["requires_confirmation"] is True
    assert result["plan"]["status"] == "awaiting_confirmation"


def test_scheduled_route_reminder_nahi_slots_pakke():
    result = demo_route("roz subah 8 baje news schedule karo")
    assert (result["route"], result["intent"]) == (
        "scheduled",
        "scheduled_create",
    )
    assert result["slots"]["schedule_title"] == "news"
    assert result["slots"]["recurrence"] == "daily"
    assert result["slots"]["run_at"].endswith("T08:00:00+05:30")
    assert result["clarification_question"] is None
    assert result["dangerous_action"] == "create_scheduled_task"
    assert result["requires_confirmation"] is True


def test_buyer_guide_route_budget_slot():
    result = demo_route("50000 budget me laptop ka buyer guide banao")
    assert (result["route"], result["intent"]) == ("buyer_guide", "buyer_guide")
    assert result["slots"]["category"] == "laptop"
    assert result["slots"]["budget"] == 50000
    assert result["clarification_question"] is None


def test_grocery_list_route_dish_sawaal_nahi():
    result = demo_route("aata, chawal, dal, doodh")
    assert (result["route"], result["intent"]) == ("shopping", "grocery_list")
    assert result["slots"]["grocery_items"] == "aata, chawal, dal, doodh"
    assert result["slots"]["dish"] is None
    assert result["slots"]["servings"] is None
    assert result["clarification_question"] is None


# --- 4. Feedback buyer_guide pasand save ------------------------------


def test_feedback_route_buyer_guide_enum_me_hai():
    for route in ("buyer_guide", "shortcut", "scheduled", "form"):
        feedback = FeedbackCreate(verdict="correct", route=route)
        assert feedback.route == route


def test_feedback_buyer_guide_pasand_api_se_save_hoti_hai(
    client, auth_headers
):
    response = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "correct",
            "route": "buyer_guide",
            "user_message": "laptop ka buyer guide banao budget 50000",
            "assistant_response": "Buyer guide tayyar hai.",
        },
    )
    assert response.status_code in (200, 201), response.text
    assert response.json()["route"] == "buyer_guide"
    rows = client.get("/v1/feedback", headers=auth_headers).json()
    assert [row["route"] for row in rows] == ["buyer_guide"]


def test_feedback_db_constraint_buyer_guide_rokta_nahi():
    from app.models.brain import BRAIN_ROUTES, Feedback

    assert "buyer_guide" in BRAIN_ROUTES
    constraints = " ".join(
        str(getattr(item, "sqltext", ""))
        for item in Feedback.__table_args__
        if hasattr(item, "sqltext")
    )
    assert "'buyer_guide'" in constraints
    assert "'shortcut'" in constraints
    assert "'scheduled'" in constraints


# --- 5. live_provider_verified asal safal call ke baad ----------------


def chat_settings():
    return settings_stub(
        AI_RUNTIME_PROVIDER="chat",
        AI_CHAT_ENDPOINT="https://model.example/v1/chat/completions",
        AI_CHAT_MODEL="chosen",
        AI_CHAT_API_KEY="private-value",
    )


def test_live_provider_verified_safal_model_call_ke_baad(monkeypatch):
    from app.ai import brain_route

    monkeypatch.setattr(brain_route, "brain_eval_score", lambda: None)
    stats = BrainStats()
    health = brain_health(chat_settings(), stats=stats)
    assert health["live_provider_verified"] is False

    patch_admission(monkeypatch)
    provider = FakeProvider(
        brain_intent("shopping", "requirements", "Samajh gaya, shopping hai.")
    )
    result = asyncio.run(
        router_with(provider, stats=stats).route(
            "mujhe shoes kharidne hain",
            user_id=uuid.uuid4(),
            db=FakeDb(),
        )
    )
    assert result["brain_source"] == "model"
    health = brain_health(chat_settings(), stats=stats)
    assert health["live_provider_verified"] is True
    assert health["live_provider_verified_provider"] == "gemini_chat"
    assert health["live_provider_verified_at"]
    # Mock/demo settings par purana saboot daava nahi banta.
    assert brain_health(settings_stub(), stats=stats)[
        "live_provider_verified"
    ] is False


def test_live_provider_verified_rules_fallback_par_true_nahi(monkeypatch):
    from app.ai import brain_route
    from shopping_ai.providers.base import ProviderError

    monkeypatch.setattr(brain_route, "brain_eval_score", lambda: None)
    patch_admission(monkeypatch)
    stats = BrainStats()

    class FailingProvider:
        name = "fake_model"

        async def understand(self, message, *, active_flow=None, history=()):
            raise ProviderError("MODEL_CONNECTION_ERROR", retryable=False)

    result = asyncio.run(
        router_with(FailingProvider(), stats=stats).route(
            "mujhe shoes kharidne hain",
            user_id=uuid.uuid4(),
            db=FakeDb(),
        )
    )
    assert result["brain_source"] == "rules_fallback"
    assert brain_health(chat_settings(), stats=stats)[
        "live_provider_verified"
    ] is False
