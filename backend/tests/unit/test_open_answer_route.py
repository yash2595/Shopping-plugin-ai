"""Khula jawab brain route par: general sawaal ka jawab, kaam surakshit.

Fake provider hai, live model NOT VERIFIED yahan. Asli baat ye siddh
hoti hai: general_question par samjhaya jawab aata hai imaandaar
source label ke saath; shopping/email jaise kaam par jawab null
rehta hai; taaza jaankari model ko jati hi nahi; model fail ho to
rules jawab label ke saath; jawab me bhai/yaar sambodhan kabhi nahi.
"""

import asyncio
import re
import uuid
from types import SimpleNamespace

from app.ai.brain_route import BrainStats, ModelBrainRouter

BHAI = re.compile(r"\b(?:bhai|bhaiya|yaar)\b", re.IGNORECASE)


def settings_stub():
    return SimpleNamespace(
        ENV="test",
        AI_DEMO_MODE=True,
        AI_PROVIDER="mock",
        AI_RUNTIME_PROVIDER="mock",
        AI_CHAT_ENDPOINT="",
        AI_CHAT_MODEL="",
        AI_CHAT_API_KEY="",
        AI_LOCAL_ENDPOINT="http://127.0.0.1:11434/v1/chat/completions",
        AI_LOCAL_MODEL="llama3.2",
        AI_LOCAL_TIMEOUT_SECONDS=5,
        AI_LOCAL_FALLBACK="deterministic",
        GEMINI_API_KEY="",
        GEMINI_MODEL="gemini-3.5-flash-lite",
        AI_CORE_TIMEOUT_SECONDS=5,
        AI_BRAIN_MAX_ATTEMPTS=2,
        AI_MAX_STEPS=8,
        AI_MAX_CONCURRENT_CALLS=8,
        MAX_AI_CALLS_PER_USER_PER_DAY=50,
        GLOBAL_AI_REQUESTS_PER_DAY=1000,
    )


def make_intent(skill, name, **updates):
    from shopping_ai.brain import BrainIntent

    return BrainIntent(
        skill=skill, intent=name, confidence=0.9,
        understood="Samajh gaya.", **updates,
    )


class FakeProvider:
    name = "fake_model"

    def __init__(self, intent_obj, answer=None, answer_error=None):
        self.intent_obj = intent_obj
        self.answer = answer
        self.answer_error = answer_error
        self.understand_calls = 0
        self.answer_calls = 0

    async def understand(self, message, **kwargs):
        self.understand_calls += 1
        return self.intent_obj

    async def answer_open(self, message, **kwargs):
        self.answer_calls += 1
        if self.answer_error is not None:
            raise self.answer_error
        return self.answer


def router_with(provider):
    info = {
        "provider": "gemini_chat", "model": "fake", "is_mock": False,
        "is_real_model": True, "configured": True, "detail": "fake",
    }
    return ModelBrainRouter(
        settings_stub(),
        provider_factory=lambda: (provider, info),
        stats=BrainStats(),
    )


def route(provider, message, **kwargs):
    return asyncio.run(router_with(provider).route(message, **kwargs))


def test_general_sawaal_ka_model_jawab_label_ke_saath():
    from shopping_ai.open_answer import OpenAnswer

    provider = FakeProvider(
        make_intent("general", "general_question"),
        answer=OpenAnswer(
            answer="Loop matlab ek kaam ko baar-baar dohrana, jab tak shart poori na ho.",
            kind="explanation",
        ),
    )
    result = route(provider, "python me loop kaise chalta hai samjhao")
    assert result["answer_source"] == "model"
    assert "Loop" in result["answer"]
    assert provider.answer_calls == 1
    assert result["attempts"] == 2  # samajh + jawab, dono admission wale
    assert not BHAI.search(result["answer"])
    assert result["white_box"]["done"].startswith("Jawab screen par")


def test_kaam_wala_intent_khula_jawab_nahi_khata():
    provider = FakeProvider(make_intent("shopping", "requirements"))
    result = route(provider, "10000 ke andar ghadi chahiye")
    assert result["answer"] is None
    assert provider.answer_calls == 0

    provider = FakeProvider(
        make_intent("email", "email_draft"),
    )
    result = route(provider, "HR ko sick leave ka mail likh do")
    assert result["answer"] is None
    assert provider.answer_calls == 0


def test_taaza_jaankari_model_ko_jati_hi_nahi():
    provider = FakeProvider(make_intent("general", "general_question"))
    result = route(provider, "aaj ka mausam kaisa hai")
    assert result["answer_kind"] == "fresh_info_unavailable"
    assert result["needs_fresh_info"] is True
    assert result["answer_source"] == "rules"
    assert provider.answer_calls == 0


def test_model_fail_to_rules_jawab_label_ke_saath():
    from shopping_ai.providers.base import ProviderError

    provider = FakeProvider(
        make_intent("general", "general_question"),
        answer_error=ProviderError("MODEL_API_ERROR", retryable=True),
    )
    result = route(provider, "250 ka 18 percent kitna hoga")
    assert result["answer_source"] == "rules_fallback"
    assert "45" in result["answer"]


def test_bina_model_hisaab_rules_se_aur_label_imaandaar():
    # Provider hi nahi (demo/rules): hisaab asal me hota hai.
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    result = asyncio.run(
        router.route("250 ka 18 percent kitna hoga", user_id=uuid.uuid4())
    )
    assert result["answer"] is not None
    assert "45" in result["answer"]
    assert result["answer_source"] == "rules"
    assert not BHAI.search(result["answer"])


def test_clarification_baaki_ho_to_jawab_nahi():
    provider = FakeProvider(
        make_intent(
            "general", "general_question",
            clarification_question="Thoda saaf bata do, kya poochhna hai?",
        )
    )
    result = route(provider, "wo wala samjhao")
    assert result["answer"] is None
    assert provider.answer_calls == 0
