from threading import Event

import pytest

from app.ai.contracts import AIProviderError
from app.ai.execution import ProviderExecutor


@pytest.mark.parametrize("failure", ["connection", "timeout", "invalid"])
def test_local_first_degrades_to_deterministic_without_cloud(failure):
    import asyncio
    import json

    import httpx
    from shopping_ai.context import BuiltContext
    from shopping_ai.intents import BasicInterpreter
    from shopping_ai.market_dialogue import MarketDraft, OfflineDetailInterpreter
    from shopping_ai.providers.chat import ChatProvider, ChatSettings
    from shopping_ai.providers.mock import MockProvider

    from app.ai.runtime import LocalFirstProvider

    calls = []

    async def handler(request):
        calls.append(str(request.url))
        if failure == "connection":
            raise httpx.ConnectError("LOCAL_SERVER_UNAVAILABLE")
        if failure == "timeout":
            await asyncio.sleep(1)
        return httpx.Response(200, json={"choices": []})

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            local = ChatProvider(
                ChatSettings(
                    local_only=True,
                    model="local",
                    endpoint="http://127.0.0.1:11434/v1/chat/completions",
                ),
                client=client,
            )
            route = LocalFirstProvider(
                local, MockProvider(), BasicInterpreter(), OfflineDetailInterpreter(), timeout=0.01
            )
            assert (await route.interpret("hello", None)).intent == "greeting"
            draft = await route.extract("brand: Example", MarketDraft())
            assert draft.brand == "Example"
            context = BuiltContext(
                payload=json.dumps(
                    {
                        "message": "battery",
                        "product": {"observation_fresh": True},
                        "facts": [
                            {
                                "fact_id": "snapshot.spec:0",
                                "key": "spec:0",
                                "value": "Battery: 5000mAh",
                            }
                        ],
                        "available_tools": [],
                        "authorization": None,
                    }
                ),
                facts=(),
                fresh=True,
            )
            decision = await route.decide(context)
            assert decision.kind == "answer" and decision.fact_ids == ["snapshot.spec:0"]

    asyncio.run(scenario())
    assert len(calls) == 3
    assert all(url.startswith("http://127.0.0.1:11434/") for url in calls)


def test_local_first_success_does_not_invoke_fallback():
    import asyncio

    from shopping_ai.intents import Meaning

    from app.ai.runtime import LocalFirstProvider

    class Local:
        async def interpret(self, message, awaiting):
            return Meaning(intent="greeting")

    class NoFallback:
        def __getattr__(self, name):
            raise AssertionError("Healthy local provider must not send data to fallback")

    route = LocalFirstProvider(Local(), NoFallback(), NoFallback(), NoFallback(), timeout=1)
    assert asyncio.run(route.interpret("hello", None)).intent == "greeting"


def test_configured_local_provider_completes_a_full_grounded_engine_response(monkeypatch):
    import asyncio
    from datetime import datetime, timezone

    from shopping_ai.models import AIRequest, ProductSnapshot
    from shopping_ai.providers.base import ProviderError
    from shopping_ai.providers.chat import ChatProvider

    from app.ai.runtime import configured_runtime
    from app.config import Settings

    async def unavailable(*args):
        raise ProviderError("MODEL_CONNECTION_ERROR")

    monkeypatch.setattr(ChatProvider, "_generate", unavailable)

    async def scenario():
        async with configured_runtime(
            Settings(_env_file=None, AI_RUNTIME_PROVIDER="local")
        ) as runtime:
            product = ProductSnapshot(
                snapshot_id="s",
                product_id="p",
                document_id="d",
                title="Phone",
                observed_at=datetime.now(timezone.utc),
                specs={"Battery": "5000 mAh"},
            )
            reply = await runtime.conversation.orchestrator.ai.decide(
                AIRequest(
                    request_id="local-response",
                    message="battery?",
                    product=product,
                    available_tools=[],
                )
            )
            assert reply.status == "answered" and reply.provider == "local_first"
            assert reply.facts[0].value == "Battery: 5000 mAh"

    asyncio.run(scenario())


def test_cancelling_local_inference_does_not_start_cloud_fallback():
    import asyncio

    from app.ai.runtime import LocalFirstProvider

    class Local:
        async def interpret(self, *args):
            await asyncio.sleep(10)

    class NoCloud:
        def __getattr__(self, name):
            raise AssertionError("Cancellation must not trigger a fallback request")

    async def scenario():
        route = LocalFirstProvider(Local(), NoCloud(), NoCloud(), NoCloud(), timeout=5)
        task = asyncio.create_task(route.interpret("private text", None))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


@pytest.mark.parametrize("case", ["one", "duplicate_id", "duplicate_origin", "untrusted"])
def test_market_configuration_rejects_unusable_or_untrusted_store_sets(case):
    import asyncio

    from app.ai.runtime import configured_runtime
    from app.config import Settings

    stores = [
        {"store_id": "amazon", "origin": "https://www.amazon.in", "search_path": "/s", "query_parameter": "k"},
        {"store_id": "flipkart", "origin": "https://www.flipkart.com", "search_path": "/search", "query_parameter": "q"},
    ]
    if case == "one":
        stores.pop()
    elif case == "duplicate_id":
        stores[1]["store_id"] = stores[0]["store_id"]
    elif case == "duplicate_origin":
        stores[1]["origin"] = stores[0]["origin"]
    else:
        stores[1]["origin"] = "https://untrusted.test"

    async def scenario():
        async with configured_runtime(Settings(_env_file=None, AI_SEARCH_STORES=stores)):
            raise AssertionError("Invalid store configuration accepted")

    with pytest.raises(ValueError, match="distinct stores"):
        asyncio.run(scenario())


def test_cloud_fallback_requires_explicit_valid_configuration():
    import asyncio

    from app.ai.runtime import configured_runtime
    from app.config import Settings

    async def scenario():
        config = Settings(_env_file=None, AI_RUNTIME_PROVIDER="local", AI_LOCAL_FALLBACK="cloud")
        async with configured_runtime(config):
            raise AssertionError("Incomplete cloud configuration should fail before any request")

    with pytest.raises(ValueError):
        asyncio.run(scenario())


@pytest.mark.parametrize("fallback", ["deterministic", "cloud"])
def test_configured_local_route_uses_cloud_only_after_explicit_opt_in(monkeypatch, fallback):
    import asyncio

    from shopping_ai.intents import Meaning
    from shopping_ai.providers.base import ProviderError
    from shopping_ai.providers.chat import ChatProvider

    from app.ai.runtime import configured_runtime
    from app.config import Settings

    calls = []

    async def generate(self, *args):
        calls.append("local" if self.settings.local_only else "cloud")
        if self.settings.local_only:
            raise ProviderError("MODEL_CONNECTION_ERROR")
        return Meaning(intent="greeting")

    monkeypatch.setattr(ChatProvider, "_generate", generate)

    async def scenario():
        config = Settings(
            _env_file=None,
            AI_RUNTIME_PROVIDER="local",
            AI_LOCAL_FALLBACK=fallback,
            AI_CHAT_ENDPOINT="https://model.example/v1/chat/completions",
            AI_CHAT_MODEL="chosen-cloud-model",
            AI_CHAT_API_KEY="test-only-key",
        )
        async with configured_runtime(config) as runtime:
            assert (
                await runtime.conversation.interpreter.interpret("hello", None)
            ).intent == "greeting"

    asyncio.run(scenario())
    assert calls == (["local", "cloud"] if fallback == "cloud" else ["local"])


def test_worker_heartbeat_only_advances_on_success(monkeypatch, tmp_path):
    import asyncio
    from contextlib import asynccontextmanager

    from app.ai import worker

    @asynccontextmanager
    async def runtime(settings):
        yield object()

    class Service:
        fail = False

        async def settle_due(self, db, limit):
            if self.fail:
                raise RuntimeError("DB unavailable")
            return 0

    service = Service()
    monkeypatch.setattr(worker, "configured_runtime", runtime)
    monkeypatch.setattr(worker, "RuntimeService", lambda *args: service)
    monkeypatch.setattr(worker.get_settings(), "AI_RUNTIME_ENABLED", True)
    path = tmp_path / "heartbeat"
    asyncio.run(worker.run(once=True, heartbeat_file=path))
    assert path.exists()
    timestamp = path.stat().st_mtime_ns
    service.fail = True
    with pytest.raises(RuntimeError, match="AI_DEADLINE_SETTLEMENT_FAILED"):
        asyncio.run(worker.run(once=True, heartbeat_file=path))
    assert path.stat().st_mtime_ns == timestamp


def test_timeout_returns_while_provider_is_blocked_and_keeps_capacity_reserved():
    started, release, finished = Event(), Event(), Event()
    executor = ProviderExecutor(1)

    def blocked():
        started.set()
        release.wait(3)
        finished.set()
        return "late result"

    try:
        with pytest.raises(TimeoutError):
            executor.call(blocked, timeout=0.05)
        assert started.is_set()
        assert not finished.is_set()
        with pytest.raises(AIProviderError, match="PROVIDER_BUSY"):
            executor.call(lambda: "must not start", timeout=1)
    finally:
        release.set()
        executor.close()
    assert finished.wait(2)


def test_provider_exception_does_not_leak_a_capacity_slot():
    executor = ProviderExecutor(1)
    try:

        def fail():
            raise AIProviderError("SAFE_CODE")

        with pytest.raises(AIProviderError, match="SAFE_CODE"):
            executor.call(fail, timeout=1)
        assert executor.call(lambda: "ok", timeout=1) == "ok"
    finally:
        executor.close()



def test_navigation_local_failure_uses_rules_without_implicit_cloud():
    import asyncio
    from app.ai.runtime import LocalFirstProvider, inference_fallback
    from shopping_ai.providers.base import ProviderError
    from shopping_ai.navigation import BrowserPlanRequest
    calls = []
    class Local:
        async def plan_navigation(self, request):
            raise ProviderError("MODEL_CONNECTION_ERROR")
    class Cloud:
        async def plan_navigation(self, request):
            calls.append(request)
            raise AssertionError("No implicit cloud navigation planning")
    route = LocalFirstProvider(Local(), Cloud(), Cloud(), Cloud(), timeout=1)
    marker = inference_fallback.set(None)
    try:
        async def scenario():
            reply = await route.plan_navigation(BrowserPlanRequest(message="open amazon"))
            return reply, inference_fallback.get()
        reply, degradation = asyncio.run(scenario())
        assert reply.status == "ready"
        assert degradation == "deterministic"
        assert calls == []
    finally:
        inference_fallback.reset(marker)
def test_local_speech_text_is_stdin_data_not_executable_command(monkeypatch):
    import base64
    import io
    import json
    import subprocess
    import wave
    from app.services.local_voice import LocalVoice, VoiceStatus, VoiceText

    wav = io.BytesIO()
    with wave.open(wav, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b"\0\0" * 4000)
    literal = "$(whoami); <speak>literal text</speak>"
    engine = LocalVoice(True, "")
    monkeypatch.setattr(engine, "status", lambda: VoiceStatus(enabled=True, transcription_ready=False, playback_ready=True))

    def execute(command, **options):
        assert json.loads(options["input"].decode("utf-8")) == {"text": literal}
        assert command[:5] == ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
        code = base64.b64decode(command[-1]).decode("utf-16-le")
        assert literal not in code and "Speak([string]$request.text)" in code
        assert "SpeakSsml" not in code and options["timeout"] == 30
        assert options["capture_output"] and options.get("shell") is not True
        return subprocess.CompletedProcess(command, 0, stdout=base64.b64encode(wav.getvalue()))

    monkeypatch.setattr(subprocess, "run", execute)
    assert base64.b64decode(engine.synthesize(VoiceText(text=literal)).audio_base64) == wav.getvalue()


def test_local_audio_rejects_invalid_input_before_loading_optional_model(tmp_path):
    import base64
    import pytest
    from app.services.local_voice import LocalVoice, VoiceAudio

    (tmp_path / "model.bin").write_bytes(b"test")
    engine = LocalVoice(True, str(tmp_path))
    for raw in ["!not-base64!", base64.b64encode(b"not an audio container" * 4).decode()]:
        with pytest.raises(ValueError):
            engine.transcribe(VoiceAudio(audio_base64=raw, content_type="audio/webm"))
    assert engine.model is None


def test_local_decoder_bounds_duration_and_silence_without_hallucinated_commands(tmp_path):
    import base64
    import io
    import wave
    from app.services.local_voice import LocalVoice, VoiceAudio

    pytest.importorskip("faster_whisper")
    (tmp_path / "model.bin").write_bytes(b"test")
    engine = LocalVoice(True, str(tmp_path))

    def clip(seconds):
        output = io.BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(1)
            audio.setframerate(1000)
            audio.writeframes(b"\x80" * int(seconds * 1000))
        return VoiceAudio(audio_base64=base64.b64encode(output.getvalue()).decode(), content_type="audio/wav")

    with pytest.raises(ValueError, match="AUDIO_TOO_LONG"):
        engine.transcribe(clip(21))
    with pytest.raises(ValueError, match="AUDIO_TOO_SHORT"):
        engine.transcribe(clip(0.1))
    silent = engine.transcribe(clip(1))
    assert silent.text == "" and silent.confidence == 0
    assert engine.model is None


def test_inworld_resolves_aarav_catalogue_id_and_keeps_credentials_server_side(monkeypatch):
    import base64
    import httpx
    from app.config import Settings
    from app.services.local_voice import LocalVoice, VoiceText

    wav = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 40
    calls = []
    def respond(request):
        calls.append(request)
        assert request.url.host == "api.inworld.ai"
        assert request.headers["Authorization"] == "Basic private-test-credential"
        if request.method == "GET":
            return httpx.Response(200, json={"voices": [{"displayName": "Aarav", "voiceId": "verified-aarav-id"}]})
        import json
        payload = json.loads(request.content)
        assert payload == {"text": "Namaste, aap kaise hain?", "voiceId": "verified-aarav-id", "modelId": "inworld-tts-2", "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 16000}}
        return httpx.Response(200, json={"audioContent": base64.b64encode(wav).decode()})
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    engine = LocalVoice(True, "", "inworld", "private-test-credential")
    assert engine.status().processing == "hybrid"
    assert base64.b64decode(engine.synthesize(VoiceText(text="Namaste, aap kaise hain?")).audio_base64) == wav
    engine.synthesize(VoiceText(text="Namaste, aap kaise hain?"))
    assert [request.method for request in calls] == ["GET", "POST", "POST"]
    assert "private-test-credential" not in str(Settings(INWORLD_API_KEY="private-test-credential"))


@pytest.mark.parametrize("case", ["missing", "ambiguous", "redirect", "invalid_audio"])
def test_inworld_never_guesses_voice_or_redirects_or_falls_back(monkeypatch, case):
    import httpx
    from app.services.local_voice import LocalVoice, VoiceText

    calls = []
    def respond(request):
        calls.append(request)
        if case == "redirect":
            return httpx.Response(307, headers={"location": "https://evil.test/steal"})
        if request.method == "GET":
            voices = [] if case == "missing" else [{"displayName": "Aarav", "voiceId": "one"}]
            if case == "ambiguous":
                voices.append({"displayName": "Aarav", "voiceId": "two"})
            return httpx.Response(200, json={"voices": voices})
        return httpx.Response(200, json={"audioContent": "bm90IGF1ZGlv"})
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    engine = LocalVoice(True, "", "inworld", "test-key")
    with pytest.raises(RuntimeError):
        engine.synthesize(VoiceText(text="Hello"))
    assert all(request.url.host == "api.inworld.ai" for request in calls)
    assert len(calls) == (2 if case == "invalid_audio" else 1)
    assert not LocalVoice(True, "", "inworld").status().playback_ready
