"""Brain routing asal me memory istemal kare (fake provider).

Consent-wali yaad model ko memory_context bankar jati hai aur jawab me
memory_used/memory_count imaandaari se dikhta hai. Consent band,
emergency, dusre user aur model-fail (rules fallback) par context
khaali / memory_used=False rehta hai. Live Gemini/Ollama NOT VERIFIED
hai; ye fake provider hai.
"""

from types import SimpleNamespace

from app.ai.brain_route import BrainStats, ModelBrainRouter
from app.routers.brain import get_model_brain_router

MESSAGE = "dost ke liye kuch badhiya sa lena hai, samajh nahi aa raha kya loon"
MEMORY_VALUE = "neela rang pasand hai, budget 3000 tak"


class CapturingModel:
    name = "fake_model"

    def __init__(self, error=None):
        self.calls = []
        self.error = error

    async def understand(self, message, *, active_flow=None, memory_context=None):
        from shopping_ai.brain import BrainIntent

        self.calls.append(
            {"message": message, "active_flow": active_flow,
             "memory_context": memory_context}
        )
        if self.error is not None:
            raise self.error
        return BrainIntent(
            skill="shopping",
            intent="requirements",
            confidence=0.9,
            understood="Samajh gaya, shopping ka kaam hai.",
        )


def _install(client, provider):
    from app.config import get_settings

    info = {
        "provider": "gemini_chat", "model": "fake", "is_mock": False,
        "is_real_model": True, "configured": True, "detail": "fake",
    }
    router = ModelBrainRouter(
        SimpleNamespace(**dict(get_settings().__dict__)),
        provider_factory=lambda: (provider, info),
        stats=BrainStats(),
    )
    client.app.dependency_overrides[get_model_brain_router] = lambda: router
    return router


def _seed_memory(client, headers):
    consent = client.post(
        "/v1/memory/consent", headers=headers, json={"memory_enabled": True}
    )
    assert consent.status_code == 200, consent.text
    created = client.post(
        "/v1/memory",
        headers=headers,
        json={"kind": "preference", "key": "pasand_rang", "value": MEMORY_VALUE},
    )
    assert created.status_code in (200, 201), created.text


def test_route_sends_consent_memory_to_model_and_reports_used(client, auth_headers):
    provider = CapturingModel()
    _install(client, provider)
    _seed_memory(client, auth_headers)

    response = client.post(
        "/v1/brain/route", headers=auth_headers, json={"message": MESSAGE}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["brain_source"] == "model"
    assert body["memory_used"] is True
    assert body["memory_count"] >= 1
    assert "yaad" in body["reason"]
    assert len(provider.calls) == 1
    assert provider.calls[0]["memory_context"]
    assert MEMORY_VALUE in provider.calls[0]["memory_context"]


def test_route_consent_off_sends_no_memory(client, auth_headers):
    provider = CapturingModel()
    _install(client, provider)
    _seed_memory(client, auth_headers)
    off = client.post(
        "/v1/memory/consent",
        headers=auth_headers,
        json={"memory_enabled": False, "delete_existing": False},
    )
    assert off.status_code == 200, off.text

    body = client.post(
        "/v1/brain/route", headers=auth_headers, json={"message": MESSAGE}
    ).json()
    assert body["brain_source"] == "model"
    assert body["memory_used"] is False
    assert body["memory_count"] == 0
    assert len(provider.calls) == 1
    assert not provider.calls[0]["memory_context"]


def test_route_never_uses_other_users_memory(client, auth_headers):
    provider = CapturingModel()
    _install(client, provider)
    _seed_memory(client, auth_headers)
    other = {
        "Authorization": "Bearer "
        + client.post("/v1/auth/register").json()["access_token"]
    }

    body = client.post(
        "/v1/brain/route", headers=other, json={"message": MESSAGE}
    ).json()
    assert body["memory_used"] is False
    assert body["memory_count"] == 0
    assert len(provider.calls) == 1
    assert not provider.calls[0]["memory_context"]


def test_route_emergency_skips_model_and_memory(client, auth_headers):
    provider = CapturingModel()
    _install(client, provider)
    _seed_memory(client, auth_headers)

    body = client.post(
        "/v1/brain/route",
        headers=auth_headers,
        json={
            "message": "seene me dard ho raha hai, saans nahi aa rahi",
            "active_flow": "shopping",
        },
    ).json()
    assert body["route"] == "emergency"
    assert body["brain_source"] == "emergency_rules"
    assert body["memory_used"] is False
    assert body["memory_count"] == 0
    assert provider.calls == []


def test_route_model_failure_rules_fallback_claims_no_memory(client, auth_headers):
    from shopping_ai.providers.base import ProviderError

    provider = CapturingModel(error=ProviderError("MODEL_API_ERROR"))
    _install(client, provider)
    _seed_memory(client, auth_headers)

    body = client.post(
        "/v1/brain/route", headers=auth_headers, json={"message": MESSAGE}
    ).json()
    # Context model tak gaya tha, par final jawab rules ka hai, isliye
    # memory_used ka daava nahi hoga.
    assert provider.calls and provider.calls[0]["memory_context"]
    assert body["brain_source"] == "rules_fallback"
    assert body["memory_used"] is False
    assert body["memory_count"] == 0
