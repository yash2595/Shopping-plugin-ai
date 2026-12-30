"""POST /v1/brain/route asal-model wiring, fake provider ke saath.

DB admission (ai_daily counter) asal test DB par chalta hai: pehli
call model se, cap ke baad labelled rules fallback aur provider call
nahi. Live Gemini/Ollama NOT VERIFIED hai; ye fake provider hai.
"""

from types import SimpleNamespace

from app.ai.brain_route import BrainStats, ModelBrainRouter
from app.routers.brain import get_model_brain_router


def _settings(**updates):
    from app.config import get_settings

    values = dict(get_settings().__dict__)
    values.update(updates)
    return SimpleNamespace(**values)


class FakeModel:
    name = "fake_model"

    def __init__(self):
        self.calls = 0

    async def understand(self, message, *, active_flow=None):
        from shopping_ai.brain import BrainIntent

        self.calls += 1
        return BrainIntent(
            skill="shopping",
            intent="requirements",
            confidence=0.9,
            understood="Samajh gaya, shopping ka kaam hai.",
        )


def _install(client, provider, **settings_updates):
    info = {
        "provider": "gemini_chat", "model": "fake", "is_mock": False,
        "is_real_model": True, "configured": True, "detail": "fake",
    }
    router = ModelBrainRouter(
        _settings(**settings_updates),
        provider_factory=lambda: (provider, info),
        stats=BrainStats(),
    )
    client.app.dependency_overrides[get_model_brain_router] = lambda: router
    return router


MESSAGE = "dost ke liye kuch badhiya sa lena hai, samajh nahi aa raha kya loon"


def test_route_uses_model_and_counts_admission(client, auth_headers, db_session):
    provider = FakeModel()
    _install(client, provider)
    response = client.post(
        "/v1/brain/route", headers=auth_headers, json={"message": MESSAGE}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["brain_source"] == "model"
    assert body["provider"] == "gemini_chat"
    assert body["route"] == "shopping"
    assert body["attempts"] == 1
    assert body["plan"]["steps"]
    assert provider.calls == 1
    # Admission asal DB counter me gaya.
    from sqlalchemy import text

    total = db_session.execute(
        text("SELECT COALESCE(SUM(count),0) FROM usage_counters WHERE key='ai_daily'")
    ).scalar()
    assert total >= 1


def test_route_cost_cap_stops_model_and_labels_fallback(client, auth_headers):
    provider = FakeModel()
    _install(client, provider, MAX_AI_CALLS_PER_USER_PER_DAY=1)
    first = client.post(
        "/v1/brain/route", headers=auth_headers, json={"message": MESSAGE}
    ).json()
    assert first["brain_source"] == "model"
    second = client.post(
        "/v1/brain/route",
        headers=auth_headers,
        json={"message": "mujhe shoes kharidne hain"},
    ).json()
    assert provider.calls == 1  # cap ke baad model call nahi hui
    assert second["brain_source"] == "rules_fallback"
    assert second["fallback_reason"] == "BRAIN_USER_CAP_REACHED"
    assert second["route"] == "shopping"


def test_route_emergency_skips_model_even_with_cap_exhausted(client, auth_headers):
    provider = FakeModel()
    _install(client, provider, MAX_AI_CALLS_PER_USER_PER_DAY=1)
    client.post("/v1/brain/route", headers=auth_headers, json={"message": MESSAGE})
    assert provider.calls == 1
    body = client.post(
        "/v1/brain/route",
        headers=auth_headers,
        json={
            "message": "seene me dard ho raha hai, saans nahi aa rahi",
            "active_flow": "shopping",
        },
    ).json()
    assert provider.calls == 1  # emergency model ka intezaar nahi karti
    assert body["route"] == "emergency"
    assert body["brain_source"] == "emergency_rules"
    assert body["active_flow_overridden"] is True
