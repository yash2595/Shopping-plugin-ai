"""Brain route asal-model wiring tests (fake provider, live NOT VERIFIED).

Admission/cost-cap, timeout, retry, imaandaar brain_source, labelled
rules fallback, emergency bina model intezaar, planner proposal aur
health status yahan siddh hote hain. Asli Gemini/Ollama call koi nahi
hoti.
"""

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.ai.brain_route import (
    BrainStats,
    DbAdmission,
    ModelBrainRouter,
    brain_health,
    brain_provider_info,
    build_brain_provider,
)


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


def intent(skill="shopping", name="requirements", **updates):
    from shopping_ai.brain import BrainIntent

    return BrainIntent(
        skill=skill, intent=name, confidence=0.9,
        understood="Samajh gaya, shopping ka kaam hai.", **updates,
    )


class FakeProvider:
    name = "fake_model"

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def understand(self, message, *, active_flow=None):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            return await outcome()
        return outcome


def router_with(provider, settings=None, stats=None):
    info = {
        "provider": "gemini_chat", "model": "fake", "is_mock": False,
        "is_real_model": True, "configured": True, "detail": "fake",
    }
    return ModelBrainRouter(
        settings or settings_stub(),
        provider_factory=lambda: (provider, info),
        stats=stats or BrainStats(),
    )


class FakeDb:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def patch_usage(monkeypatch, counts):
    """UsageRepository ko fake counts do; har call ek count khata hai."""
    from app.repositories import usage_repo

    state = {"calls": 0}

    def increment(self, db, user_id, day, key):
        state["calls"] += 1
        value = counts.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(
        usage_repo.UsageRepository, "increment_and_get_count", increment
    )
    return state


MESSAGE = "dost ke liye kuch badhiya sa lena hai, samajh nahi aa raha kya loon"


def test_model_success_is_labelled_model_with_plan_and_admission(monkeypatch):
    usage = patch_usage(monkeypatch, [1])
    provider = FakeProvider([intent()])
    db = FakeDb()
    result = asyncio.run(
        router_with(provider).route(
            MESSAGE, user_id=uuid.uuid4(), db=db
        )
    )
    assert result["brain_source"] == "model"
    assert result["provider"] == "gemini_chat"
    assert result["fallback_used"] is False
    assert result["attempts"] == 1
    assert provider.calls == 1
    assert usage["calls"] == 1  # admission har attempt se pehle
    assert db.commits == 1 and db.rollbacks == 0
    assert result["plan"]["skill"] == "shopping"
    assert [s["step_id"] for s in result["plan"]["steps"]][0] == "understand"
    assert result["white_box"]["heard"] == MESSAGE


def test_retryable_failure_retries_with_admission_each_attempt(monkeypatch):
    from shopping_ai.providers.base import ProviderError

    usage = patch_usage(monkeypatch, [1, 2])
    provider = FakeProvider(
        [ProviderError("MODEL_RATE_LIMIT", retryable=True), intent()]
    )
    result = asyncio.run(
        router_with(provider).route(MESSAGE, user_id=uuid.uuid4(), db=FakeDb())
    )
    assert result["brain_source"] == "model"
    assert result["attempts"] == 2
    assert provider.calls == 2
    assert usage["calls"] == 2  # retry cap bypass nahi karta


def test_provider_failure_is_labelled_rules_fallback(monkeypatch):
    from shopping_ai.providers.base import ProviderError

    patch_usage(monkeypatch, [1, 2])
    stats = BrainStats()
    provider = FakeProvider(
        [
            ProviderError("MODEL_CONNECTION_ERROR", retryable=True),
            ProviderError("MODEL_CONNECTION_ERROR", retryable=True),
        ]
    )
    result = asyncio.run(
        router_with(provider, stats=stats).route(
            "mujhe shoes kharidne hain", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["brain_source"] == "rules_fallback"
    assert result["fallback_used"] is True
    assert result["fallback_reason"] == "MODEL_CONNECTION_ERROR"
    assert result["provider"] == "gemini_chat"  # kaun fail hua, saaf hai
    assert result["route"] == "shopping"
    assert stats.fallback_count == 1
    assert stats.last_fallback_reason == "MODEL_CONNECTION_ERROR"


def test_model_timeout_falls_back_labelled(monkeypatch):
    patch_usage(monkeypatch, [1])

    async def slow():
        await asyncio.sleep(10)
        return intent()

    provider = FakeProvider([slow])
    settings = settings_stub(AI_CORE_TIMEOUT_SECONDS=0.05, AI_BRAIN_MAX_ATTEMPTS=1)
    result = asyncio.run(
        router_with(provider, settings=settings).route(
            "mujhe shoes kharidne hain", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["brain_source"] == "rules_fallback"
    assert result["fallback_reason"] == "MODEL_TIMEOUT"


def test_user_cost_cap_stops_model_before_call(monkeypatch):
    patch_usage(monkeypatch, [51])  # cap 50 se upar
    provider = FakeProvider([intent()])
    db = FakeDb()
    result = asyncio.run(
        router_with(provider).route(
            "mujhe shoes kharidne hain", user_id=uuid.uuid4(), db=db
        )
    )
    assert provider.calls == 0  # cap par model call hui hi nahi
    assert result["brain_source"] == "rules_fallback"
    assert result["fallback_reason"] == "BRAIN_USER_CAP_REACHED"
    assert db.rollbacks == 1 and db.commits == 0  # denied attempt quota nahi khata


def test_global_cost_cap_stops_model_before_call(monkeypatch):
    patch_usage(
        monkeypatch,
        [HTTPException(status_code=429, detail={"code": "GLOBAL_USAGE_LIMIT_REACHED"})],
    )
    provider = FakeProvider([intent()])
    result = asyncio.run(
        router_with(provider).route(
            "mujhe shoes kharidne hain", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert provider.calls == 0
    assert result["brain_source"] == "rules_fallback"
    assert result["fallback_reason"] == "BRAIN_DAILY_CAP_REACHED"


def test_emergency_never_waits_for_model_or_admission(monkeypatch):
    def exploding_factory():
        raise AssertionError("emergency me provider banna hi nahi chahiye")

    router = ModelBrainRouter(
        settings_stub(), provider_factory=exploding_factory, stats=BrainStats()
    )
    result = asyncio.run(
        router.route(
            "seene me dard ho raha hai, saans nahi aa rahi",
            "shopping",
            user_id=uuid.uuid4(),
            db=FakeDb(),
        )
    )
    assert result["route"] == "emergency"
    assert result["brain_source"] == "emergency_rules"
    assert result["attempts"] == 0
    assert result["active_flow_overridden"] is True
    assert len(result["plan"]["steps"]) == 1


def test_continuation_is_model_first_when_provider_configured(monkeypatch):
    """Model-first: asli provider laga ho to "haan, ye wala" bhi model
    hi history/active-flow ke saath samajhta hai; backend-rules
    continuation bypass nahi chalta."""
    patch_usage(monkeypatch, [1])
    provider = FakeProvider([intent()])
    result = asyncio.run(
        router_with(provider).route(
            "haan, ye wala", "shopping", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert provider.calls == 1
    assert result["route"] == "shopping"
    assert result["brain_source"] == "model"


def test_dangerous_model_proposal_waits_for_confirmation(monkeypatch):
    patch_usage(monkeypatch, [1])
    provider = FakeProvider(
        [
            intent(
                name="add_to_cart",
                dangerous_action="add_to_cart",
                requires_confirmation=True,
            )
        ]
    )
    result = asyncio.run(
        router_with(provider).route(
            "ye wala cart me daal do", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["brain_source"] == "model"
    assert result["requires_confirmation"] is True
    assert result["dangerous_action"] == "add_to_cart"
    assert result["plan"]["status"] == "awaiting_confirmation"
    dangerous = [s for s in result["plan"]["steps"] if s["kind"] == "dangerous_proposal"]
    assert len(dangerous) == 1
    assert dangerous[0]["status"] == "awaiting_confirmation"


def test_mock_demo_is_rules_only_never_model():
    result = asyncio.run(
        ModelBrainRouter(settings_stub(), stats=BrainStats()).route(
            "mujhe shoes kharidne hain", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["brain_source"] in ("rules_only", "deterministic_route")
    assert result["provider"] in ("rules_only_demo", "deterministic_route")
    assert result["attempts"] == 0
    assert result["fallback_used"] is False


def test_real_provider_selected_but_unconfigured_is_labelled_fallback():
    settings = settings_stub(AI_PROVIDER="gemini", GEMINI_API_KEY="")
    result = asyncio.run(
        ModelBrainRouter(settings, stats=BrainStats()).route(
            "mujhe shoes kharidne hain", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["brain_source"] == "rules_fallback"
    assert result["fallback_reason"] == "PROVIDER_NOT_CONFIGURED"
    assert result["provider"] == "gemini"


def test_provider_info_selection_and_no_secrets():
    assert brain_provider_info(settings_stub())["provider"] == "rules_only_demo"
    assert brain_provider_info(settings_stub())["is_mock"] is True
    chat = brain_provider_info(
        settings_stub(
            AI_RUNTIME_PROVIDER="chat",
            AI_CHAT_ENDPOINT="https://model.example/v1/chat/completions",
            AI_CHAT_MODEL="chosen",
            AI_CHAT_API_KEY="private-value",
        )
    )
    assert chat["provider"] == "gemini_chat" and chat["configured"] is True
    assert "private-value" not in str(chat)
    local = brain_provider_info(settings_stub(AI_RUNTIME_PROVIDER="local"))
    assert local["provider"] == "ollama_local" and local["is_real_model"] is True
    gemini = brain_provider_info(
        settings_stub(AI_PROVIDER="gemini", GEMINI_API_KEY="private-value")
    )
    assert gemini["provider"] == "gemini" and gemini["configured"] is True
    assert "private-value" not in str(gemini)


def test_build_provider_mock_none_and_unconfigured_raises():
    provider, info, closables = build_brain_provider(settings_stub())
    assert provider is None and info["is_mock"] is True and closables == []
    with pytest.raises(ValueError, match="PROVIDER_NOT_CONFIGURED"):
        build_brain_provider(settings_stub(AI_PROVIDER="gemini", GEMINI_API_KEY=""))


def test_brain_health_shape(monkeypatch):
    import app.ai.brain_route as brain_route

    monkeypatch.setattr(brain_route, "brain_eval_score", lambda: None)
    health = brain_health(settings_stub())
    assert health["provider"] == "rules_only_demo"
    assert health["is_mock"] is True
    assert health["is_real_model"] is False
    assert "fallback_count" in health
    assert health["eval"] is None  # uplabdh na ho to imaandaar None
    assert health["live_provider_verified"] is False


def test_db_admission_commit_and_denied_rollback(monkeypatch):
    from shopping_ai.brain import AdmissionDenied

    patch_usage(monkeypatch, [1, 99])
    db = FakeDb()
    admission = DbAdmission(db, uuid.uuid4(), settings_stub())
    asyncio.run(admission())
    assert db.commits == 1
    with pytest.raises(AdmissionDenied):
        asyncio.run(admission())
    assert db.rollbacks == 1


# -- backend legacy Gemini adapter: fake client, koi asli call nahi -----

def _legacy_gemini(response=None, error=None):
    from app.ai.gemini import GeminiProvider

    class FakeModels:
        def generate_content(self, **kwargs):
            if error:
                raise error
            return SimpleNamespace(text=response)

    client = SimpleNamespace(models=FakeModels())
    return GeminiProvider(api_key="fake", model="fake-model", client=client)


def _legacy_request():
    from app.ai.contracts import AIRequest

    return AIRequest(user_text="battery kaisi hai?")


def test_legacy_gemini_success_and_invalid_json():
    from app.ai.contracts import AIProviderError

    provider = _legacy_gemini(response='{"text": "Battery acchi hai."}')
    assert provider.decide(_legacy_request()).text == "Battery acchi hai."
    with pytest.raises(AIProviderError, match="PROVIDER_INVALID_RESPONSE"):
        _legacy_gemini(response="not json").decide(_legacy_request())
    with pytest.raises(AIProviderError, match="PROVIDER_INVALID_RESPONSE"):
        _legacy_gemini(response='{"unknown": 1}').decide(_legacy_request())


def test_legacy_gemini_429_and_timeout_codes():
    from app.ai.contracts import AIProviderError

    rate = SimpleNamespace(code=429)
    error = Exception("quota private detail")
    error.code = 429
    with pytest.raises(AIProviderError, match="PROVIDER_RATE_LIMIT") as caught:
        _legacy_gemini(error=error).decide(_legacy_request())
    assert "private" not in str(caught.value)
    assert rate.code == 429
    with pytest.raises(AIProviderError, match="PROVIDER_TIMEOUT"):
        _legacy_gemini(error=TimeoutError("slow")).decide(_legacy_request())


# -- structured action contract: slots/actions/negated/correction ------
# Frontend isi contract se asal action chalata hai, isliye har raaste
# (model, rules_fallback, rules_only, deterministic, emergency,
# backend_rules, continuation) par ye asal BrainIntent se aana chahiye;
# jahan pata nahi wahan null/khaali, invent kabhi nahi.

_SLOT_KEYS = {
    "category", "budget", "use_case", "colour", "size",
    "brand", "material", "recipient", "subject", "symptom",
    # Calendar slots (reminder/bill confirmation contract).
    "reminder_title", "remind_at", "recurrence",
    "bill_name", "bill_kind", "amount_inr", "due_date",
    # Travel slots (yatra confirmation contract).
    "travel_mode", "origin", "destination", "travel_date",
    "return_date", "travellers", "nights", "budget_inr",
    # Grocery/recipe slots.
    "dish", "servings", "have_at_home", "excluded_ingredients",
    "allergy", "grocery_items",
    # Shortcut/scheduled slots (parity confirmation contract).
    "shortcut_name", "trigger_phrase", "shortcut_goal", "shortcut_phrase",
    "schedule_title", "run_at",
}


def _assert_empty_contract(result):
    assert set(result["slots"]) == _SLOT_KEYS
    assert all(value is None for value in result["slots"].values())
    assert result["actions"] == []
    assert result["negated"] is False
    assert result["correction"] is False
    assert result["clarification_question"] is None


def test_model_contract_slots_actions_from_real_intent(monkeypatch):
    patch_usage(monkeypatch, [1])
    provider = FakeProvider(
        [
            intent(
                slots={
                    "category": "shoes",
                    "budget": "2500.50",
                    "use_case": "gym",
                    "colour": "blue",
                    "size": "9",
                    "brand": "nike",
                    "recipient": "dost",
                },
                correction=True,
            )
        ]
    )
    result = asyncio.run(
        router_with(provider).route(MESSAGE, user_id=uuid.uuid4(), db=FakeDb())
    )
    assert result["brain_source"] == "model"
    assert result["slots"] == {
        "category": "shoes",
        "budget": 2500.5,  # Decimal -> JSON number, string nahi
        "use_case": "gym",
        "colour": "blue",
        "size": "9",
        "brand": "Nike",  # slot sheet Title case
        "material": None,
        "recipient": "friend",  # slot sheet canonical
        "subject": None,
        "symptom": None,
        "reminder_title": None,
        "remind_at": None,
        "recurrence": None,
        "bill_name": None,
        "bill_kind": None,
        "amount_inr": None,
        "due_date": None,
        "travel_mode": None,
        "origin": None,
        "destination": None,
        "travel_date": None,
        "return_date": None,
        "travellers": None,
        "nights": None,
        "budget_inr": None,
        "dish": None,
        "servings": None,
        "have_at_home": None,
        "excluded_ingredients": None,
        "allergy": None,
        "grocery_items": None,
        "shortcut_name": None,
        "trigger_phrase": None,
        "shortcut_goal": None,
        "shortcut_phrase": None,
        "schedule_title": None,
        "run_at": None,
    }
    assert isinstance(result["slots"]["budget"], float)
    assert result["actions"] == []
    assert result["negated"] is False
    assert result["correction"] is True
    assert result["clarification_question"] is None


def test_model_compound_open_reviews_actions_ordered(monkeypatch):
    patch_usage(monkeypatch, [1])
    provider = FakeProvider(
        [
            intent(
                name="review_verdict",
                actions=[
                    {"tool": "open_offer", "reference": "ordinal", "ordinal": 2},
                    {
                        "tool": "scroll_to_reviews",
                        "reference": "ordinal",
                        "ordinal": 2,
                    },
                    {
                        "tool": "analyze_reviews",
                        "reference": "ordinal",
                        "ordinal": 2,
                    },
                    {
                        "tool": "review_verdict",
                        "reference": "ordinal",
                        "ordinal": 2,
                    },
                ],
            )
        ]
    )
    result = asyncio.run(
        router_with(provider).route(MESSAGE, user_id=uuid.uuid4(), db=FakeDb())
    )
    assert result["brain_source"] == "model"
    assert result["intent"] == "review_verdict"
    assert result["actions"] == [
        {"tool": "open_offer", "reference": "ordinal", "ordinal": 2},
        {"tool": "scroll_to_reviews", "reference": "ordinal", "ordinal": 2},
        {"tool": "analyze_reviews", "reference": "ordinal", "ordinal": 2},
        {"tool": "review_verdict", "reference": "ordinal", "ordinal": 2},
    ]


def test_deterministic_compound_open_reviews_contract():
    result = asyncio.run(
        ModelBrainRouter(settings_stub(), stats=BrainStats()).route(
            "dusra wala kholo aur reviews padhke batao lena chahiye ya nahi",
            user_id=uuid.uuid4(),
            db=FakeDb(),
        )
    )
    assert result["brain_source"] == "deterministic_route"
    assert result["intent"] == "review_verdict"
    # BrainIntent.actions bole hue kram me, jaisa parser ne diya.
    assert [a["tool"] for a in result["actions"]] == [
        "open_offer",
        "analyze_reviews",
        "review_verdict",
    ]
    assert all(a["reference"] == "ordinal" and a["ordinal"] == 2
               for a in result["actions"])
    assert result["negated"] is False


def test_negated_contract_actions_always_empty():
    result = asyncio.run(
        ModelBrainRouter(settings_stub(), stats=BrainStats()).route(
            "pehla mat kholo", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["intent"] == "open_offer"
    assert result["negated"] is True
    assert result["actions"] == []  # mana ki hui cheez execute kabhi nahi
    assert result["requires_confirmation"] is False
    assert result["dangerous_action"] is None


def test_rules_only_shopping_slots_and_clarification():
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    result = asyncio.run(
        router.route(
            "mujhe phone chahiye 15000 tak", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["brain_source"] == "rules_only"
    assert result["slots"]["category"] == "phone"
    assert result["slots"]["budget"] == 15000.0
    assert result["slots"]["colour"] is None
    assert result["actions"] == []

    vague = asyncio.run(
        router.route("kuch chahiye", user_id=uuid.uuid4(), db=FakeDb())
    )
    assert vague["clarification_question"]
    assert "Kya chahiye" in vague["clarification_question"]
    assert all(value is None for value in vague["slots"].values())


def test_rules_fallback_contract_correction_and_slots(monkeypatch):
    from shopping_ai.providers.base import ProviderError

    patch_usage(monkeypatch, [1, 2])
    provider = FakeProvider(
        [
            ProviderError("MODEL_CONNECTION_ERROR", retryable=True),
            ProviderError("MODEL_CONNECTION_ERROR", retryable=True),
        ]
    )
    result = asyncio.run(
        router_with(provider).route(
            "kala nahi neela shoes 3000 tak",
            user_id=uuid.uuid4(),
            db=FakeDb(),
        )
    )
    assert result["brain_source"] == "rules_fallback"
    assert result["correction"] is True
    assert result["negated"] is False
    assert result["slots"]["category"] == "shoes"
    assert result["slots"]["colour"] == "blue"  # nayi value jeet-ti hai
    assert result["slots"]["budget"] == 3000.0


def test_emergency_and_continuation_contract_empty_not_invented():
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    emergency = asyncio.run(
        router.route(
            "seene me dard ho raha hai, saans nahi aa rahi",
            "shopping",
            user_id=uuid.uuid4(),
            db=FakeDb(),
        )
    )
    assert emergency["brain_source"] == "emergency_rules"
    _assert_empty_contract(emergency)  # symptom bhi invent nahi

    continuation = asyncio.run(
        router.route("haan, ye wala", "shopping", user_id=uuid.uuid4(), db=FakeDb())
    )
    assert continuation["brain_source"] == "backend_rules"
    assert continuation["intent"] == "continuation"
    _assert_empty_contract(continuation)


def test_unconfigured_fallback_is_ai_rules_with_slots_labelled():
    settings = settings_stub(AI_PROVIDER="gemini", GEMINI_API_KEY="")
    result = asyncio.run(
        ModelBrainRouter(settings, stats=BrainStats()).route(
            "mujhe shoes kharidne hain", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert result["brain_source"] == "rules_fallback"
    assert result["fallback_reason"] == "PROVIDER_NOT_CONFIGURED"
    assert result["fallback_used"] is True
    # Fallback ai/ brain rules hain: asal slots aate hain, label
    # imaandaar hai — model ka daava nahi, slots invent bhi nahi.
    assert result["slots"]["category"] == "shoes"


def test_route_response_schema_contract_shape():
    from pydantic import ValidationError

    from app.schemas.brain import RouteResponse

    base = {
        "heard": "dusra kholo",
        "understood": "Dusra product kholna hai.",
        "route": "shopping",
        "intent": "open_offer",
        "reason": "test",
        "confidence": 0.9,
        "brain_source": "deterministic_route",
        "slots": {"category": "shoes", "budget": 2000},
        "actions": [{"tool": "open_offer", "reference": "ordinal", "ordinal": 2}],
        "negated": False,
        "correction": False,
        "clarification_question": None,
    }
    parsed = RouteResponse.model_validate(base)
    dumped = parsed.model_dump(mode="json")
    assert dumped["slots"]["budget"] == 2000.0
    assert set(dumped["slots"]) == _SLOT_KEYS
    assert dumped["actions"] == [
        {"tool": "open_offer", "reference": "ordinal", "ordinal": 2}
    ]
    # Ordinal bina ordinal-reference (ya ulta) schema par hi rukta hai.
    bad = dict(base, actions=[{"tool": "open_offer", "reference": "selected",
                                "ordinal": 2}])
    with pytest.raises(ValidationError):
        RouteResponse.model_validate(bad)
    bad_budget = dict(base, slots={"budget": -5})
    with pytest.raises(ValidationError):
        RouteResponse.model_validate(bad_budget)


# -- travel (yatra) brain jod: route/slots/action calendar pattern par --


def test_travel_rules_route_slots_and_confirmation():
    """Demo/rules raasta: 'Delhi se Jaipur kal train dikhao' par
    route=travel, slots bhare, dangerous create_travel_plan sirf
    proposal hai — requires_confirmation ke bina aage nahi badhega."""
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    result = asyncio.run(
        router.route(
            "Delhi se Jaipur kal train dikhao",
            user_id=uuid.uuid4(), db=FakeDb(),
        )
    )
    assert result["route"] == "travel"
    assert result["intent"] == "travel_search"
    assert result["slots"]["travel_mode"] == "train"
    assert result["slots"]["origin"] == "Delhi"
    assert result["slots"]["destination"] == "Jaipur"
    assert result["slots"]["travel_date"] is not None
    # Jo bola nahi wo null — budget/travellers invent nahi hote.
    assert result["slots"]["budget_inr"] is None
    assert result["slots"]["travellers"] is None
    assert result["dangerous_action"] == "create_travel_plan"
    assert result["requires_confirmation"] is True
    assert result["plan"]["skill"] == "travel"
    dangerous = [
        step for step in result["plan"]["steps"]
        if step["dangerous_action"] == "create_travel_plan"
    ]
    assert len(dangerous) == 1
    assert dangerous[0]["requires_confirmation"] is True


def test_travel_incomplete_asks_clarification_no_dangerous():
    """Tareekh na ho to plan proposal nahi banta: clarification aata
    hai, dangerous_action/requires_confirmation dono band rehte hain."""
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    result = asyncio.run(
        router.route(
            "Delhi se Jaipur train dikhao",
            user_id=uuid.uuid4(), db=FakeDb(),
        )
    )
    assert result["route"] == "travel"
    assert result["intent"] == "travel_search"
    assert result["slots"]["travel_date"] is None
    assert result["clarification_question"]
    assert result["dangerous_action"] is None
    assert result["requires_confirmation"] is False


def test_travel_model_contract_slots_from_real_intent(monkeypatch):
    """Model travel intent de to slots/action waisi hi contract me
    aate hain; budget_inr Decimal -> JSON number banta hai."""
    patch_usage(monkeypatch, [1])
    provider = FakeProvider(
        [
            intent(
                skill="travel",
                name="travel_search",
                slots={
                    "travel_mode": "hotel",
                    "destination": "Jaipur",
                    "travel_date": "2027-01-15",
                    "nights": 2,
                    "travellers": 2,
                    "budget_inr": "5000.50",
                },
                dangerous_action="create_travel_plan",
                requires_confirmation=True,
            )
        ]
    )
    # Model-first: deterministic travel route model ko bypass nahi
    # karta; asal yatra wali baat par model ka intent hi contract hai.
    result = asyncio.run(
        router_with(provider).route(
            "Jaipur me hotel chahiye, 15 January se 2 raat rukna hai",
            user_id=uuid.uuid4(), db=FakeDb(),
        )
    )
    assert result["brain_source"] == "model"
    assert result["route"] == "travel"
    assert result["slots"]["travel_mode"] == "hotel"
    assert result["slots"]["destination"] == "Jaipur"
    assert result["slots"]["origin"] is None
    assert result["slots"]["travel_date"] == "2027-01-15"
    assert result["slots"]["nights"] == 2
    assert result["slots"]["travellers"] == 2
    assert result["slots"]["budget_inr"] == 5000.5
    assert isinstance(result["slots"]["budget_inr"], float)
    assert result["dangerous_action"] == "create_travel_plan"
    assert result["requires_confirmation"] is True


def test_travel_emergency_first_and_continuation_flow():
    """Emergency travel flow ke beech me bhi pehle jayegi; chhota
    'haan' jawab travel flow me hi rahega, model call nahi hogi."""
    router = ModelBrainRouter(settings_stub(), stats=BrainStats())
    emergency = asyncio.run(
        router.route(
            "train me seene me dard ho raha hai, saans nahi aa rahi",
            "travel",
            user_id=uuid.uuid4(), db=FakeDb(),
        )
    )
    assert emergency["route"] == "emergency"
    assert emergency["emergency"] is True
    assert emergency["active_flow_overridden"] is True
    _assert_empty_contract(emergency)

    continuation = asyncio.run(
        router.route("haan", "travel", user_id=uuid.uuid4(), db=FakeDb())
    )
    assert continuation["route"] == "travel"
    assert continuation["intent"] == "continuation"
    _assert_empty_contract(continuation)


def test_travel_unconfigured_fallback_ai_rules_slots_labelled():
    """Provider configured na ho to ai/ rules fallback travel slots ke
    saath aata hai, label rules_fallback imaandaar hai.
    'Train ki yaad dila' reminder hi rahega, travel nahi banega."""
    settings = settings_stub(AI_PROVIDER="gemini", GEMINI_API_KEY="")
    router = ModelBrainRouter(settings, stats=BrainStats())
    result = asyncio.run(
        router.route(
            "Delhi se Jaipur kal train dikhao",
            user_id=uuid.uuid4(), db=FakeDb(),
        )
    )
    assert result["route"] == "travel"
    assert result["intent"] == "travel_search"
    assert result["fallback_reason"] == "PROVIDER_NOT_CONFIGURED"
    assert result["slots"]["origin"] == "Delhi"
    assert result["slots"]["destination"] == "Jaipur"

    reminder = asyncio.run(
        router.route(
            "train ki yaad dila dena", user_id=uuid.uuid4(), db=FakeDb()
        )
    )
    assert reminder["route"] == "reminder"
