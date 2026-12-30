"""Optional core runtime composition. All providers are owned by app lifespan."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

from shopping_ai.brain import BrainInterpreter
from shopping_ai.config import AIConfig
from shopping_ai.intents import (
    BasicInterpreter,
    social_fallback,
)
from shopping_ai.market import Store, india_store_catalogue
from shopping_ai.market_dialogue import (
    OfflineDetailInterpreter,
    is_shopping_request,
    validate_detail_proposal,
)
from shopping_ai.providers.base import ProviderError
from shopping_ai.providers.chat import ChatProvider, ChatSettings
from shopping_ai.providers.mock import MockProvider
from shopping_ai.providers.speech import AudioService, SpeechProvider, SpeechSettings
from shopping_ai.runtime import create_runtime

inference_fallback = ContextVar("inference_fallback", default=None)
cloud_fallback_allowed = ContextVar("cloud_fallback_allowed", default=False)


class LocalFirstProvider:
    """Inference-only degradation; fallback never dispatches or executes an action."""

    name = "local_first"

    def __init__(
        self,
        local,
        decisions,
        interpreter,
        details,
        *,
        timeout,
        fallback_kind="deterministic",
    ):
        self.local = local
        self.decisions, self.interpreter, self.details = decisions, interpreter, details
        self.timeout = timeout
        self.fallback_kind = fallback_kind

    async def _call(self, operation, fallback, *args):
        try:
            async with asyncio.timeout(self.timeout):
                return await getattr(self.local, operation)(*args)
        except (ProviderError, TimeoutError):
            kind = self.fallback_kind
            if kind == "cloud" and not cloud_fallback_allowed.get():
                from shopping_ai.navigation import RulesBrowserPlanner

                kind = "deterministic"
                fallback = {
                    "decide": MockProvider,
                    "interpret": BasicInterpreter,
                    "extract": OfflineDetailInterpreter,
                    "plan_navigation": RulesBrowserPlanner,
                }[operation]()
            inference_fallback.set(kind)
            return await getattr(fallback, operation)(*args)

    async def plan_navigation(self, request):
        from shopping_ai.navigation import RulesBrowserPlanner

        fallback = (
            self.decisions if self.fallback_kind == "cloud" else RulesBrowserPlanner()
        )
        return await self._call("plan_navigation", fallback, request)

    async def decide(self, context):
        return await self._call("decide", self.decisions, context)

    async def interpret(self, message, awaiting):
        # Literal/validated exact routes deterministic hain (market ke
        # seedhe sawaal, refresh, shoe intake): model ka intezaar nahi,
        # model override bhi nahi. Baaki concept samajh local model ki hai,
        # rules sirf flagged fallback hain.
        from shopping_ai.intents import explicit_refresh_request
        from shopping_ai.market_dialogue import is_shoe_shopping_request

        known = await BasicInterpreter().interpret(message, awaiting)
        if known.intent in {
            "market_costs", "market_savings", "market_coverage",
            "market_exclusions", "market_availability",
        }:
            return known
        if is_shoe_shopping_request(message) or explicit_refresh_request(message):
            return await BasicInterpreter().interpret(message, awaiting)
        return await self._call("interpret", self.interpreter, message, awaiting)

    async def understand(self, message, *, active_flow=None, memory_context=None):
        """Brain samajh: pehle Ollama local, fail par flagged fallback.

        Cloud fallback sirf explicit opt-in (cloud_fallback_allowed) par;
        warna imaandaar rules. Cancellation kabhi fallback nahi chalata.
        memory_context (consent-wali yaad) local ko jata hai; cloud par
        bhi sirf usi explicit opt-in ke saath jata hai.
        """
        extra = {"memory_context": memory_context} if memory_context else {}
        try:
            async with asyncio.timeout(self.timeout):
                return await self.local.understand(
                    message, active_flow=active_flow, **extra
                )
        except (ProviderError, TimeoutError):
            if self.fallback_kind == "cloud" and cloud_fallback_allowed.get():
                inference_fallback.set("cloud")
                return await self.interpreter.understand(
                    message, active_flow=active_flow, **extra
                )
            # Rules ko model bolkar mat do: error uthao taaki BrainInterpreter
            # flagged rules fallback chalaye (fallback_used=True, reason ke saath).
            inference_fallback.set("deterministic")
            raise ProviderError("LOCAL_MODEL_UNAVAILABLE") from None

    async def converse(self, message, language, history):
        # Social remarks stay local even when an optional cloud fallback is enabled.
        # No product/page context or cross-user conversation is retained here.
        converse = getattr(self.local, "converse", None)
        if converse is None:
            return social_fallback(message, language)
        try:
            async with asyncio.timeout(min(12, self.timeout)):
                return await converse(message, language, history)
        except (ProviderError, TimeoutError):
            inference_fallback.set("deterministic")
            return social_fallback(message, language)

    async def extract(self, message, draft):
        if draft.product_kind is not None or is_shopping_request(message):
            try:
                known = await OfflineDetailInterpreter().extract(message, draft)
                return validate_detail_proposal(draft, known, message)
            except ValueError:
                # Ambiguous literal details are clarification, never model licence
                # to choose one of the user's conflicting sizes/colours.
                return draft
        return await self._call("extract", self.details, message, draft)


@asynccontextmanager
async def configured_runtime(settings):
    if settings.AI_RELEVANT_STORES_ENABLED:
        explicit = tuple(
            Store.model_validate(store) for store in settings.AI_SEARCH_STORES
        )
        if len({store.store_id for store in explicit}) != len(explicit) or len(
            {store.origin for store in explicit}
        ) != len(explicit):
            raise ValueError("Duplicate configured store IDs or origins")
        stores = {
            store.store_id: store.model_dump() for store in india_store_catalogue()
        }
        for store in explicit:
            original = stores.get(store.store_id, {})
            if original and original["origin"] != store.origin:
                raise ValueError(
                    "A curated retailer ID cannot be reassigned to another origin"
                )
            stores[store.store_id] = original | store.model_dump(exclude_unset=True)
        settings.AI_SEARCH_STORES = list(stores.values())
        settings.AI_BROWSER_ORIGINS = tuple(
            dict.fromkeys(
                (
                    *settings.AI_BROWSER_ORIGINS,
                    *(store["origin"] for store in stores.values()),
                )
            )
        )
    for origin in settings.AI_BROWSER_ORIGINS:
        parsed = urlsplit(origin)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.port not in (None, 443)
        ):
            raise ValueError("AI_BROWSER_ORIGINS requires plain trusted HTTPS origins")
    stores = tuple(Store.model_validate(store) for store in settings.AI_SEARCH_STORES)
    if stores and (
        not 2 <= len(stores) <= 32
        or len({store.store_id for store in stores}) != len(stores)
        or len({store.origin for store in stores}) != len(stores)
        or any(store.origin not in settings.AI_BROWSER_ORIGINS for store in stores)
    ):
        raise ValueError(
            "Search requires 2-32 distinct stores with explicitly allowed browser origins"
        )
    real_model = settings.AI_PROVIDER == "gemini" or settings.AI_RUNTIME_PROVIDER in {
        "chat",
        "local",
    }
    config = AIConfig(
        provider="gemini" if real_model else "mock",
        model=(
            settings.GEMINI_MODEL
            if settings.AI_PROVIDER == "gemini"
            else settings.AI_CHAT_MODEL or settings.AI_LOCAL_MODEL or None
        )
        if real_model
        else None,
        timeout_seconds=float(settings.AI_CORE_TIMEOUT_SECONDS),
        max_concurrent_calls=settings.AI_MAX_CONCURRENT_CALLS,
        max_steps=settings.AI_MAX_STEPS,
        max_snapshot_age_seconds=settings.AI_MAX_SNAPSHOT_AGE_SECONDS,
        search_timeout_seconds=settings.AI_SEARCH_TIMEOUT_SECONDS,
        brain_max_attempts=getattr(settings, "AI_BRAIN_MAX_ATTEMPTS", 2),
        environment=settings.ENV,
        demo_mode=getattr(settings, "AI_DEMO_MODE", False),
    )
    async with AsyncExitStack() as stack:
        decisions, interpreter, details = (
            MockProvider(),
            BasicInterpreter(),
            OfflineDetailInterpreter(),
        )
        if settings.AI_RUNTIME_PROVIDER == "chat" or (
            settings.AI_RUNTIME_PROVIDER == "local"
            and settings.AI_LOCAL_FALLBACK == "cloud"
        ):
            decisions = await stack.enter_async_context(
                ChatProvider(
                    ChatSettings(
                        endpoint=settings.AI_CHAT_ENDPOINT,
                        model=settings.AI_CHAT_MODEL,
                        api_key=settings.AI_CHAT_API_KEY or None,
                    ),
                    config,
                    navigation_model=settings.AI_CHAT_NAVIGATION_MODEL or None,
                )
            )
            interpreter = details = decisions
        if settings.AI_RUNTIME_PROVIDER == "local":
            local = await stack.enter_async_context(
                ChatProvider(
                    ChatSettings(
                        local_only=True,
                        endpoint=settings.AI_LOCAL_ENDPOINT,
                        model=settings.AI_LOCAL_MODEL,
                        token_parameter="max_tokens",
                    ),
                    config.model_copy(
                        update={
                            "timeout_seconds": float(settings.AI_LOCAL_TIMEOUT_SECONDS)
                        }
                    ),
                    navigation_model=settings.AI_LOCAL_NAVIGATION_MODEL or None,
                )
            )
            decisions = LocalFirstProvider(
                local,
                decisions,
                interpreter,
                details,
                timeout=settings.AI_LOCAL_TIMEOUT_SECONDS,
                fallback_kind=settings.AI_LOCAL_FALLBACK,
            )
            interpreter = details = decisions
        # Brain: asli model primary interpreter hai. Mock/demo me provider
        # None hai, result me rules_only saaf dikhta hai. Har model attempt
        # admission cap se guzarta hai; fallback inference_fallback me
        # flagged hota hai taaki reply me chhupa na rahe.
        from app.ai.execution import BrainAdmission

        if settings.AI_RUNTIME_PROVIDER in {"chat", "local"}:
            interpreter = BrainInterpreter(
                interpreter,
                max_attempts=config.brain_max_attempts,
                timeout_seconds=float(settings.AI_CORE_TIMEOUT_SECONDS),
                admission=BrainAdmission(settings.GLOBAL_AI_REQUESTS_PER_DAY),
                on_fallback=lambda _reason: inference_fallback.set("deterministic"),
            )
        else:
            interpreter = BrainInterpreter(None)
        speech = None
        if settings.AI_STT_ENDPOINT or settings.AI_TTS_ENDPOINT:
            speech = await stack.enter_async_context(
                SpeechProvider(
                    SpeechSettings(
                        stt=AudioService(
                            endpoint=settings.AI_STT_ENDPOINT,
                            model=settings.AI_STT_MODEL,
                            api_key=settings.AI_STT_API_KEY or None,
                        ),
                        tts=AudioService(
                            endpoint=settings.AI_TTS_ENDPOINT,
                            model=settings.AI_TTS_MODEL,
                            api_key=settings.AI_TTS_API_KEY or None,
                        ),
                        voice=settings.AI_TTS_VOICE,
                        output_format=settings.AI_TTS_FORMAT,
                    ),
                    config,
                )
            )
        yield create_runtime(
            decisions,
            interpreter=interpreter,
            detail_interpreter=details,
            transcriber=speech,
            synthesizer=speech,
            config=config,
            stores=stores,
        )
