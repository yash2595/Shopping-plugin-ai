from threading import Event

import pytest

from app.ai.contracts import AIProviderError
from app.ai.execution import ProviderExecutor


def test_literal_offer_questions_do_not_wait_for_or_send_data_to_a_model():
    import asyncio
    from shopping_ai.intents import BasicInterpreter
    from shopping_ai.market_dialogue import OfflineDetailInterpreter
    from shopping_ai.providers.mock import MockProvider
    from app.ai.runtime import LocalFirstProvider

    route = LocalFirstProvider(object(), MockProvider(), BasicInterpreter(), OfflineDetailInterpreter(), timeout=0.01)

    async def check():
        for message in ("offers kya hai", "discounts dikhao", "coupon available hai"):
            assert (await route.interpret(message, None)).intent == "market_costs"

    asyncio.run(check())


def test_curated_relevant_store_flag_composes_origins_and_catalogue_without_network():
    import asyncio
    from app.ai.runtime import configured_runtime
    from app.config import Settings
    settings = Settings(AI_RUNTIME_PROVIDER='mock', AI_SEARCH_STORES=[], AI_RELEVANT_STORES_ENABLED=True)
    async def check():
        async with configured_runtime(settings) as runtime:
            assert len(runtime.conversation.stores) == 19
            assert 'https://in.puma.com' in settings.AI_BROWSER_ORIGINS
            assert 'https://www.myntra.com' in settings.AI_BROWSER_ORIGINS
            assert len(settings.AI_BROWSER_ORIGINS) == len(set(settings.AI_BROWSER_ORIGINS))
    asyncio.run(check())


@pytest.mark.parametrize('case', ['duplicate', 'reassigned'])
def test_relevant_catalogue_rejects_duplicate_configuration_and_reassigned_brand_origin(case):
    import asyncio
    from app.ai.runtime import configured_runtime
    from app.config import Settings
    store = {'store_id': 'puma_official', 'origin': 'https://in.puma.com', 'search_path': '/in/en/search', 'query_parameter': 'q'}
    entries = [store, store] if case == 'duplicate' else [store | {'origin': 'https://evil.test'}]
    settings = Settings(AI_RUNTIME_PROVIDER='mock', AI_RELEVANT_STORES_ENABLED=True, AI_SEARCH_STORES=entries)
    async def check():
        async with configured_runtime(settings):
            pytest.fail('Invalid catalogue must fail before provider startup')
    with pytest.raises(ValueError):
        asyncio.run(check())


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
@pytest.mark.parametrize("allowed", [False, True])
def test_configured_local_route_uses_cloud_only_after_explicit_opt_in(monkeypatch, fallback, allowed):
    import asyncio

    from shopping_ai.intents import Meaning
    from shopping_ai.providers.base import ProviderError
    from shopping_ai.providers.chat import ChatProvider

    from app.ai.runtime import cloud_fallback_allowed, configured_runtime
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
        marker = cloud_fallback_allowed.set(allowed)
        try:
            async with configured_runtime(config) as runtime:
                assert (
                    await runtime.conversation.interpreter.interpret("hello", None)
                ).intent == "greeting"
        finally:
            cloud_fallback_allowed.reset(marker)

    asyncio.run(scenario())
    assert calls == (["local", "cloud"] if fallback == "cloud" and allowed else ["local"])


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


@pytest.mark.parametrize('cleanup_fails', [False, True])
def test_scheduled_retention_failure_does_not_stop_deadline_worker(monkeypatch, tmp_path, cleanup_fails):
    import asyncio
    from contextlib import asynccontextmanager
    from app.ai import worker

    @asynccontextmanager
    async def runtime(settings):
        yield object()

    class Deadlines:
        async def settle_due(self, db, limit):
            return 0

    calls = []
    class Cleanup:
        def run_cleanup_job(self, db):
            calls.append('cleanup')
            if cleanup_fails:
                raise RuntimeError('private error must not be logged')

    monkeypatch.setattr(worker, 'configured_runtime', runtime)
    monkeypatch.setattr(worker, 'RuntimeService', lambda *args: Deadlines())
    monkeypatch.setattr(worker, 'MaintenanceService', Cleanup)
    monkeypatch.setattr(worker.get_settings(), 'AI_RUNTIME_ENABLED', True)
    monkeypatch.setattr(worker.get_settings(), 'RETENTION_CLEANUP_INTERVAL_SECONDS', 86400)
    path = tmp_path / 'heartbeat'
    asyncio.run(worker.run(once=True, heartbeat_file=path))
    assert calls == ['cleanup'] and path.exists()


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

def test_local_model_cannot_override_literal_shoe_intake_or_choose_ambiguous_sizes():
    import asyncio

    from shopping_ai.market_dialogue import MarketDraft

    from app.ai.runtime import LocalFirstProvider

    class NeverCalled:
        async def interpret(self, *args):
            pytest.fail("A known shoe request must keep its validated intake route")

        async def extract(self, *args):
            pytest.fail("Literal shoe details must not be guessed by a model")

    async def scenario():
        provider = LocalFirstProvider(*(NeverCalled() for _ in range(4)), timeout=1)
        message = "I need Puma black shoes size 10."
        assert (await provider.interpret(message, None)).intent == "market_search"
        assert (await provider.interpret("refresh prices", None)).intent == "market_refresh"
        draft = await provider.extract(message, MarketDraft())
        assert draft.brand == "Puma" and draft.attributes == {"colour": "black", "size": "10"}
        selected = await provider.extract("Runner", draft)
        assert selected.model == "Runner" and "size system" not in selected.attributes
        ambiguous = await provider.extract("UK 10 or US 11", selected)
        assert ambiguous == selected

    asyncio.run(scenario())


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
    # 90 second ki 64kbps recording lagbhag 720 KB hoti hai; purani
    # 240 KB seema use reject kar deti thi, nayi 960 KB seema nahi.
    long_webm = b"\x1aE\xdf\xa3" + b"\0" * 720000
    decoded = engine._decode_audio(
        VoiceAudio(audio_base64=base64.b64encode(long_webm).decode(), content_type="audio/webm")
    )
    assert len(decoded) == 720004
    too_long = b"\x1aE\xdf\xa3" + b"\0" * 960000
    # Seema se bada audio schema (base64 lambai) par hi reject hota hai;
    # dono raaste ValueError hi dete hain, model load nahi hota.
    with pytest.raises(ValueError, match="INVALID_AUDIO_SIZE|string_too_long"):
        engine._decode_audio(
            VoiceAudio(audio_base64=base64.b64encode(too_long).decode(), content_type="audio/webm")
        )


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
        engine.transcribe(clip(121))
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
        assert payload["text"].startswith("[Speak clearly in Hindi,")
        assert payload["text"].endswith("Namaste, aap kaise hain?")
        assert payload["voiceId"] == "verified-aarav-id" and payload["language"] == "hi-IN"
        assert payload["audioConfig"] == {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000, "speakingRate": 0.95}
        assert payload["deliveryMode"] == "STABLE" and payload["enhanceGeneration"] is True
        return httpx.Response(200, json={"audioContent": base64.b64encode(wav).decode()})
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    engine = LocalVoice(True, "", "inworld", "private-test-credential")
    assert engine.status().processing == "hybrid"
    assert base64.b64decode(engine.synthesize(VoiceText(text="Namaste, aap kaise hain?")).audio_base64) == wav
    engine.synthesize(VoiceText(text="Namaste, aap kaise hain?"))
    assert [request.method for request in calls] == ["GET", "POST", "POST"]
    assert "private-test-credential" not in str(Settings(INWORLD_API_KEY="private-test-credential"))


def test_speech_delivery_cannot_be_overridden_by_product_brackets_or_markup(monkeypatch):
    import base64
    from app.services.local_voice import LocalVoice, VoiceText

    calls = []
    engine = LocalVoice(True, "", "inworld", "test-key", voice_id="verified")
    engine.voice_verified = True
    def response(client, method, path, **kwargs):
        calls.append(kwargs["json"])
        return {"audioContent": base64.b64encode(b"RIFF" + b"\0" * 4 + b"WAVE" + b"\0" * 40).decode()}
    monkeypatch.setattr(engine, "inworld_json", response)
    engine.synthesize(VoiceText(text='[shouting] Puma [128GB] <break time="10s"/> UK 10 costs INR 2499.'))
    payload = calls[0]
    assert payload["text"].count("[") == payload["text"].count("]") == 1
    assert '<break' not in payload["text"] and '128GB' in payload["text"]
    assert 'UK 10 costs INR 2499.' in payload["text"]
    assert "language" not in payload  # English content is not forced into Hindi.


def test_local_social_failure_never_uses_cloud_or_changes_product_context():
    import asyncio
    from app.ai.runtime import LocalFirstProvider
    from shopping_ai.providers.base import ProviderError
    class Local:
        async def converse(self, *args):
            raise ProviderError("MODEL_CONNECTION_ERROR")
    class Cloud:
        async def converse(self, *args):
            pytest.fail("Social fallback must remain local")
    route = LocalFirstProvider(Local(), Cloud(), Cloud(), Cloud(), timeout=1, fallback_kind="cloud")
    reply = asyncio.run(route.converse("main theek hoon", "hi-Latn", ()))
    assert "accha laga" in reply.text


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


def test_configured_inworld_id_cannot_silently_speak_as_a_different_voice(monkeypatch):
    import httpx
    from app.services.local_voice import LocalVoice, VoiceText

    methods = []
    def respond(request):
        methods.append(request.method)
        return httpx.Response(200, json={"voices": [{"displayName": "Aarav", "voiceId": "catalogue-aarav"}]})
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    engine = LocalVoice(True, "", "inworld", "test-key", voice_id="wrong-voice")
    with pytest.raises(RuntimeError, match="INWORLD_VOICE_ID_NAME_MISMATCH"):
        engine.synthesize(VoiceText(text="Namaste"))
    assert methods == ["GET"]
    assert not engine.voice_verified


@pytest.mark.parametrize('detected_language', ['en', 'hi', 'ur'])
def test_local_asr_hints_are_fixed_vocabulary_without_commands_or_user_page_context(monkeypatch, tmp_path, detected_language):
    import base64
    import io
    import wave
    from types import SimpleNamespace
    np = pytest.importorskip('numpy')
    faster_whisper = pytest.importorskip('faster_whisper')
    from app.services.local_voice import LocalVoice, VoiceAudio

    calls = []
    class Recognizer:
        def __init__(self, *args, **kwargs):
            assert kwargs['local_files_only'] and kwargs['device'] == 'cpu'
        def transcribe(self, audio, **kwargs):
            calls.append(kwargs)
            return [SimpleNamespace(text='Flipkart on headphone search', no_speech_prob=0.01, avg_logprob=-0.2)], SimpleNamespace(language=detected_language)
    monkeypatch.setattr(faster_whisper, 'WhisperModel', Recognizer)
    (tmp_path / 'model.bin').write_bytes(b'fixture')
    pcm=(np.sin(np.arange(8000)*0.2)*10000).astype(np.int16).tobytes()
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(16000); output.writeframes(pcm)
    result=LocalVoice(True,str(tmp_path)).transcribe(VoiceAudio(audio_base64=base64.b64encode(buffer.getvalue()).decode(),content_type='audio/wav'))
    assert result.text == 'Flipkart on headphone search' and result.confidence > 0.55
    assert 'hotwords' not in calls[0]  # Preserve arbitrary shopping nouns without a shoe vocabulary bias.
    assert calls[0]['temperature'] == 0 and calls[0]['condition_on_previous_text'] is False
    assert 'initial_prompt' not in calls[0] and 'language' not in calls[0]
    assert len(calls) == (2 if detected_language == 'ur' else 1)
    if detected_language == 'ur':
        assert calls[1] == calls[0] | {'language': 'hi'}


@pytest.mark.parametrize('text,compression,accepted', [
    ('1000 ' * 30, 1.0, False),
    ('A fabricated repetitive speech segment', 3.0, False),
    ('2 0 1 0 0 1', 1.0, True),
])
def test_asr_repetition_is_rejected_without_dropping_a_spoken_postcode(monkeypatch, tmp_path, text, compression, accepted):
    import base64
    import io
    import wave
    from types import SimpleNamespace

    np = pytest.importorskip('numpy')
    faster_whisper = pytest.importorskip('faster_whisper')
    from app.services.local_voice import LocalVoice, VoiceAudio

    class Recognizer:
        def __init__(self, *args, **kwargs):
            pass
        def transcribe(self, audio, **kwargs):
            return [SimpleNamespace(text=text, no_speech_prob=0.01, avg_logprob=-0.1,
                                    compression_ratio=compression)], SimpleNamespace(language='en')

    monkeypatch.setattr(faster_whisper, 'WhisperModel', Recognizer)
    (tmp_path / 'model.bin').write_bytes(b'fixture')
    buffer = io.BytesIO()
    pcm = (np.sin(np.arange(8000) * 0.2) * 10000).astype(np.int16).tobytes()
    with wave.open(buffer, 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(16000)
        output.writeframes(pcm)
    result = LocalVoice(True, str(tmp_path)).transcribe(VoiceAudio(
        audio_base64=base64.b64encode(buffer.getvalue()).decode(), content_type='audio/wav'))
    assert bool(result.text) is accepted
    if accepted:
        assert result.text == text and result.confidence > 0.55
    else:
        assert result.text == '' and result.confidence == 0


def test_quiet_words_after_silence_reach_asr_without_changing_capture_duration(monkeypatch, tmp_path):
    import base64
    import io
    import wave
    from types import SimpleNamespace

    np = pytest.importorskip('numpy')
    faster_whisper = pytest.importorskip('faster_whisper')
    from app.services.local_voice import LocalVoice, VoiceAudio

    observed = []
    class Recognizer:
        def __init__(self, *args, **kwargs):
            pass
        def transcribe(self, audio, **kwargs):
            observed.append(audio)
            return [SimpleNamespace(text='Open Amazon', no_speech_prob=0.01,
                                    avg_logprob=-0.2, compression_ratio=1)], SimpleNamespace(language='en')

    monkeypatch.setattr(faster_whisper, 'WhisperModel', Recognizer)
    (tmp_path / 'model.bin').write_bytes(b'fixture')
    pcm = np.concatenate([np.zeros(32000), np.sin(np.arange(6400) * 0.2) * 250, np.zeros(32000)]).astype(np.int16)
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(16000)
        output.writeframes(pcm.tobytes())
    result = LocalVoice(True, str(tmp_path)).transcribe(VoiceAudio(
        audio_base64=base64.b64encode(buffer.getvalue()).decode(), content_type='audio/wav'))
    assert result.text == 'Open Amazon' and result.confidence > 0.55
    assert result.duration_seconds == 4.4
    assert len(observed) == 1 and 6400 <= len(observed[0]) < len(pcm)
