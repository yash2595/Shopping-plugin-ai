"""Voice provider wiring: Gemini primary, ElevenLabs/Inworld optional, local.

Sab fake provider/transport se chalta hai — asli key ya network kabhi
nahi. Bina key imaandaar not-ready + 503, nakli success kabhi nahi.
Provider badalna sirf config ka kaam hai, ye bhi yahin proof hai.
"""

import base64
import io
import json
import wave
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError


def wav_bytes(seconds=0.25):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b"\0\0" * int(16000 * seconds))
    return buffer.getvalue()


def audio_payload(raw=None, content_type="audio/wav"):
    return {
        "audio_base64": base64.b64encode(raw or wav_bytes()).decode(),
        "content_type": content_type,
    }


def use_engine(client, engine):
    from app.routers.runtime import voice_service

    client.app.dependency_overrides[voice_service] = lambda: engine


def inworld_engine(transport=None, api_key="test-inworld-key-not-real"):
    from app.services.local_voice import LocalVoice

    return LocalVoice(
        True,
        "",
        output_provider="inworld",
        api_key=api_key,
        stt_provider="inworld",
        inworld_transport=transport,
    )


def gemini_engine(provider=None, api_key=""):
    from app.services.local_voice import LocalVoice

    return LocalVoice(
        True,
        "",
        output_provider="gemini",
        stt_provider="gemini",
        gemini_api_key=api_key,
        gemini_provider=provider,
    )


def elevenlabs_engine(transport=None, api_key="test-elevenlabs-key-not-real", voice_id="voice123"):
    from app.services.local_voice import LocalVoice

    return LocalVoice(
        True,
        "",
        output_provider="elevenlabs",
        stt_provider="elevenlabs",
        elevenlabs_api_key=api_key,
        elevenlabs_voice_id=voice_id,
        elevenlabs_transport=transport,
    )


# --- ElevenLabs ready dhaancha -------------------------------------------


def test_elevenlabs_without_key_is_not_ready_and_503_never_fake(client, auth_headers):
    use_engine(client, elevenlabs_engine(api_key=""))
    assert client.get("/v1/ai/voice/status").status_code == 401
    assert client.post("/v1/ai/voice/transcribe", json=audio_payload()).status_code == 401
    assert client.post("/v1/ai/voice/synthesize", json={"text": "Namaste"}).status_code == 401

    body = client.get("/v1/ai/voice/status", headers=auth_headers).json()
    assert body["stt_provider"] == "elevenlabs"
    assert body["output_provider"] == "elevenlabs"
    assert body["processing"] == "elevenlabs"
    assert body["transcription_ready"] is False
    assert body["playback_ready"] is False

    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 503
    assert stt.json()["error"]["code"] == "ELEVENLABS_STT_NOT_CONFIGURED"
    assert "text" not in stt.json()
    # Anokha text: chhoti awaaz cache se baj sakti hai, provider fail
    # par bhi cache hit 200 dega — fail raasta jaanchne ke liye naya text.
    tts = client.post(
        "/v1/ai/voice/synthesize",
        headers=auth_headers,
        json={"text": "Namaste, ye fail jaanch wali anokhi line hai"},
    )
    assert tts.status_code == 503
    assert tts.json()["error"]["code"] == "ELEVENLABS_TTS_NOT_CONFIGURED"
    assert "audio_base64" not in tts.json()


def test_elevenlabs_fake_transport_stt_and_tts_flow(client, auth_headers):
    seen = []

    def handler(request):
        seen.append(request)
        assert request.headers["xi-api-key"] == "test-elevenlabs-key-not-real"
        if request.url.path == "/v1/speech-to-text":
            assert b"scribe_v1" in request.content
            assert wav_bytes() in request.content
            return httpx.Response(
                200, json={"text": "flipkart kholo", "language_probability": 0.99}
            )
        assert request.url.path == "/v1/text-to-speech/voice123"
        assert request.url.params["output_format"] == "pcm_16000"
        payload = json.loads(request.content)
        assert payload == {"text": "Namaste", "model_id": "eleven_multilingual_v2"}
        return httpx.Response(
            200, content=b"\0\0" * 4000, headers={"content-type": "audio/pcm"}
        )

    use_engine(client, elevenlabs_engine(httpx.MockTransport(handler)))
    body = client.get("/v1/ai/voice/status", headers=auth_headers).json()
    assert body["transcription_ready"] is True
    assert body["playback_ready"] is True

    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 200, stt.text
    # language_probability ko confidence nahi banaya gaya.
    assert stt.json() == {
        "text": "flipkart kholo",
        "confidence": None,
        "duration_seconds": None,
        "processing": "elevenlabs",
    }
    tts = client.post(
        "/v1/ai/voice/synthesize", headers=auth_headers, json={"text": "Namaste"}
    )
    assert tts.status_code == 200, tts.text
    assert tts.json()["processing"] == "elevenlabs"
    raw = base64.b64decode(tts.json()["audio_base64"])
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    assert len(seen) == 2


def test_elevenlabs_missing_text_is_503_never_fake(client, auth_headers):
    def handler(request):
        return httpx.Response(200, json={"unexpected": "shape"})

    use_engine(client, elevenlabs_engine(httpx.MockTransport(handler)))
    result = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert result.status_code == 503
    assert result.json()["error"]["code"] == "ELEVENLABS_STT_FAILED"
    assert "text" not in result.json()


def test_gemini_rate_limit_is_labelled_429(client, auth_headers):
    class RateLimited:
        async def transcribe(self, clip, *, language):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

        async def synthesize(self, text, *, language):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    use_engine(client, gemini_engine(provider=RateLimited()))
    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 429
    assert stt.json()["error"]["code"] == "GEMINI_STT_RATE_LIMITED"
    tts = client.post(
        "/v1/ai/voice/synthesize", headers=auth_headers, json={"text": "Namaste"}
    )
    assert tts.status_code == 429
    assert tts.json()["error"]["code"] == "GEMINI_TTS_RATE_LIMITED"


# --- Inworld optional STT -------------------------------------------------


def test_inworld_stt_without_key_is_not_ready_and_503_never_fake(client, auth_headers):
    use_engine(client, inworld_engine(api_key=""))
    assert client.get("/v1/ai/voice/status").status_code == 401
    assert client.post("/v1/ai/voice/transcribe", json=audio_payload()).status_code == 401

    status = client.get("/v1/ai/voice/status", headers=auth_headers)
    assert status.status_code == 200
    body = status.json()
    assert body["stt_provider"] == "inworld"
    assert body["output_provider"] == "inworld"
    assert body["processing"] == "inworld"
    assert body["transcription_ready"] is False
    assert body["playback_ready"] is False

    blocked = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "INWORLD_STT_NOT_CONFIGURED"
    assert "text" not in blocked.json()


def test_inworld_stt_fake_transport_flow_string_and_object(client, auth_headers):
    seen = []
    replies = [
        {"transcription": "flipkart kholo"},
        {"transcription": {"text": "amazon kholo", "confidence": 0.8}},
    ]

    def handler(request):
        seen.append(request)
        assert request.url.path == "/stt/v1/transcribe"
        assert request.headers["authorization"] == "Basic test-inworld-key-not-real"
        payload = json.loads(request.content)
        assert payload["transcribeConfig"] == {
            "modelId": "inworld/inworld-stt-1.5",
            "audioEncoding": "AUTO_DETECT",
            "language": "hi-IN",
        }
        assert base64.b64decode(payload["audioData"]["content"]) == wav_bytes()
        return httpx.Response(200, json=replies[len(seen) - 1])

    use_engine(client, inworld_engine(httpx.MockTransport(handler)))
    status = client.get("/v1/ai/voice/status", headers=auth_headers).json()
    assert status["transcription_ready"] is True
    assert status["processing"] == "inworld"

    first = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert first.status_code == 200, first.text
    assert first.json() == {
        "text": "flipkart kholo",
        "confidence": None,
        "duration_seconds": None,
        "processing": "inworld",
    }
    second = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert second.status_code == 200, second.text
    assert second.json()["text"] == "amazon kholo"
    assert second.json()["confidence"] == 0.8
    assert second.json()["processing"] == "inworld"
    assert len(seen) == 2


def test_inworld_stt_missing_transcription_is_503_never_fake(client, auth_headers):
    def handler(request):
        return httpx.Response(200, json={"unexpected": "shape"})

    use_engine(client, inworld_engine(httpx.MockTransport(handler)))
    result = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert result.status_code == 503
    assert result.json()["error"]["code"] == "INWORLD_STT_FAILED"
    assert "text" not in result.json()


def test_inworld_stt_invalid_audio_rejected_before_provider(client, auth_headers):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"transcription": "kabhi nahi"})

    use_engine(client, inworld_engine(httpx.MockTransport(handler)))
    bad = audio_payload(b"not an audio container at all........", "audio/wav")
    result = client.post("/v1/ai/voice/transcribe", headers=auth_headers, json=bad)
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "INVALID_AUDIO"
    assert calls == []


# --- Gemini fallback STT/TTS ---------------------------------------------


class FakeGemini:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def transcribe(self, clip, *, language):
        self.calls.append(("transcribe", clip.format, language))
        if self.fail:
            raise RuntimeError("provider down, key=test-secret-never-leak")
        return SimpleNamespace(text="flipkart kholo", confidence=None)

    async def synthesize(self, text, *, language):
        self.calls.append(("synthesize", text, language))
        if self.fail:
            raise RuntimeError("provider down, key=test-secret-never-leak")
        return SimpleNamespace(format="wav", data=wav_bytes())


def test_gemini_without_key_is_not_ready_and_503_never_fake(client, auth_headers):
    use_engine(client, gemini_engine(api_key=""))
    assert client.get("/v1/ai/voice/status").status_code == 401
    assert client.post("/v1/ai/voice/synthesize", json={"text": "Namaste"}).status_code == 401

    body = client.get("/v1/ai/voice/status", headers=auth_headers).json()
    assert body["stt_provider"] == "gemini"
    assert body["output_provider"] == "gemini"
    assert body["processing"] == "gemini"
    assert body["transcription_ready"] is False
    assert body["playback_ready"] is False
    assert body["voice_name"] == "Gemini Kore"

    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 503
    assert stt.json()["error"]["code"] == "GEMINI_STT_NOT_CONFIGURED"
    assert "text" not in stt.json()
    tts = client.post(
        "/v1/ai/voice/synthesize", headers=auth_headers, json={"text": "Namaste"}
    )
    assert tts.status_code == 503
    assert tts.json()["error"]["code"] == "GEMINI_TTS_NOT_CONFIGURED"
    assert "audio_base64" not in tts.json()


def test_gemini_fake_provider_flow_and_quota(client, auth_headers, monkeypatch):
    from app.config import get_settings

    fake = FakeGemini()
    use_engine(client, gemini_engine(provider=fake))
    monkeypatch.setattr(get_settings(), "MAX_SPEECH_CALLS_PER_USER_PER_DAY", 2)

    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 200, stt.text
    # Confidence/duration provider ne diye nahi: imaandaar null.
    assert stt.json() == {
        "text": "flipkart kholo",
        "confidence": None,
        "duration_seconds": None,
        "processing": "gemini",
    }
    tts = client.post(
        "/v1/ai/voice/synthesize", headers=auth_headers, json={"text": "Namaste"}
    )
    assert tts.status_code == 200, tts.text
    assert tts.json()["processing"] == "gemini"
    assert base64.b64decode(tts.json()["audio_base64"]) == wav_bytes()
    assert fake.calls == [
        ("transcribe", "wav", "hi-Latn"),
        ("synthesize", "Namaste", "hi-Latn"),
    ]
    # Quota Gemini raaste par bhi lagta hai.
    limited = client.post(
        "/v1/ai/voice/synthesize", headers=auth_headers, json={"text": "again"}
    )
    assert limited.status_code == 429


def test_gemini_provider_failure_is_503_and_never_leaks(client, auth_headers):
    use_engine(client, gemini_engine(provider=FakeGemini(fail=True)))
    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 503
    assert stt.json()["error"]["code"] == "GEMINI_STT_FAILED"
    # Anokha text: chhoti awaaz cache se baj sakti hai, provider fail
    # par bhi cache hit 200 dega — fail raasta jaanchne ke liye naya text.
    tts = client.post(
        "/v1/ai/voice/synthesize",
        headers=auth_headers,
        json={"text": "Namaste, ye gemini fail jaanch wali anokhi line hai"},
    )
    assert tts.status_code == 503
    assert tts.json()["error"]["code"] == "GEMINI_TTS_FAILED"
    assert "test-secret-never-leak" not in stt.text + tts.text


# --- Provider badalna sirf config hai ------------------------------------


def test_switching_provider_by_config_only_keeps_voice_flow(client, auth_headers):
    """gemini -> elevenlabs -> inworld -> local: sirf naam badla."""
    from app.services.local_voice import LocalVoice

    def handler(request):
        return httpx.Response(200, json={"transcription": "flipkart kholo"})

    def eleven_handler(request):
        return httpx.Response(200, json={"text": "flipkart kholo"})

    engines = [
        (gemini_engine(provider=FakeGemini()), "gemini", "gemini"),
        (
            elevenlabs_engine(httpx.MockTransport(eleven_handler)),
            "elevenlabs",
            "elevenlabs",
        ),
        (inworld_engine(httpx.MockTransport(handler)), "inworld", "inworld"),
    ]
    for engine, provider, processing in engines:
        use_engine(client, engine)
        body = client.get("/v1/ai/voice/status", headers=auth_headers).json()
        assert body["stt_provider"] == provider
        assert body["processing"] == processing
        assert body["transcription_ready"] is True
        result = client.post(
            "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
        )
        assert result.status_code == 200, result.text
        assert result.json()["text"] == "flipkart kholo"
        assert result.json()["processing"] == provider

    # Local raasta: model file na ho to imaandaar not-ready, koi
    # chupke cloud fallback nahi.
    use_engine(client, LocalVoice(True, "", stt_provider="local"))
    body = client.get("/v1/ai/voice/status", headers=auth_headers).json()
    assert body["stt_provider"] == "local"
    assert body["processing"] == "local"
    assert body["transcription_ready"] is False
    blocked = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "LOCAL_TRANSCRIPTION_UNAVAILABLE"


def test_provider_aliases_map_and_alias_wins():
    from app.config import Settings

    primary = Settings(
        ENV="test",
        STT_PROVIDER="gemini",
        TTS_PROVIDER="gemini",
        LLM_PROVIDER="gemini",
        _env_file=None,
    )
    assert primary.AI_STT_PROVIDER == "gemini"
    assert primary.AI_VOICE_OUTPUT_PROVIDER == "gemini"
    assert primary.AI_PROVIDER == "gemini"

    eleven = Settings(
        ENV="test",
        STT_PROVIDER="elevenlabs",
        TTS_PROVIDER="elevenlabs",
        _env_file=None,
    )
    assert eleven.AI_STT_PROVIDER == "elevenlabs"
    assert eleven.AI_VOICE_OUTPUT_PROVIDER == "elevenlabs"

    # Dono diye hon to saaf naam jeet-ta hai.
    both = Settings(
        ENV="test",
        STT_PROVIDER="gemini",
        AI_STT_PROVIDER="local",
        TTS_PROVIDER="gemini",
        AI_VOICE_OUTPUT_PROVIDER="windows",
        LLM_PROVIDER="local",
        AI_RUNTIME_PROVIDER="mock",
        _env_file=None,
    )
    assert both.AI_STT_PROVIDER == "gemini"
    assert both.AI_VOICE_OUTPUT_PROVIDER == "gemini"
    assert both.AI_RUNTIME_PROVIDER == "local"

    chat = Settings(ENV="test", LLM_PROVIDER="chat", AI_CHAT_ENDPOINT="https://example.test/v1/chat/completions", AI_CHAT_MODEL="m", _env_file=None)
    assert chat.AI_RUNTIME_PROVIDER == "chat"

    # Alias khaali = purana naam/default chalta hai.
    blank = Settings(ENV="test", STT_PROVIDER="", TTS_PROVIDER=" ", _env_file=None)
    assert blank.AI_STT_PROVIDER == "local"
    assert blank.AI_VOICE_OUTPUT_PROVIDER == "windows"


def test_wrong_provider_name_is_honest_config_error_no_fallback():
    from app.config import Settings

    for kwargs in (
        {"STT_PROVIDER": "banana"},
        {"TTS_PROVIDER": "banana"},
        {"LLM_PROVIDER": "banana"},
        {"AI_STT_PROVIDER": "banana"},
        {"AI_VOICE_OUTPUT_PROVIDER": "banana"},
    ):
        with pytest.raises(ValidationError):
            Settings(ENV="test", _env_file=None, **kwargs)


def test_voice_config_defaults_and_no_key_never_crashes_app():
    from app.config import Settings

    defaults = Settings(ENV="test", _env_file=None)
    assert defaults.AI_STT_PROVIDER == "local"
    assert defaults.AI_VOICE_OUTPUT_PROVIDER == "windows"
    assert defaults.INWORLD_STT_MODEL == "inworld/inworld-stt-1.5"
    assert defaults.INWORLD_STT_LANGUAGE == "hi-IN"
    assert defaults.GEMINI_STT_MODEL == "gemini-3.5-flash-lite"
    assert defaults.GEMINI_TTS_MODEL == "gemini-3.8-flash-lite-tts"
    assert defaults.GEMINI_TTS_VOICE == "Kore"
    assert defaults.GEMINI_MODEL == "gemini-3.5-flash-lite"
    assert defaults.GEMINI_SPEECH_MIN_INTERVAL_SECONDS == 4.0
    assert defaults.ELEVENLABS_STT_MODEL == "scribe_v1"
    assert defaults.ELEVENLABS_TTS_MODEL == "eleven_multilingual_v2"
    assert defaults.elevenlabs_configured is False
    assert defaults.inworld_configured is False
    assert defaults.gemini_configured is False

    # Sirf voice ke liye cloud chuna, key nahi: config banti hai,
    # crash nahi; not-ready status/503 endpoint par dikhta hai.
    cloud_no_key = Settings(
        ENV="development",
        AI_DEMO_MODE=True,
        JOB_SECRET="x" * 40,
        STT_PROVIDER="inworld",
        TTS_PROVIDER="gemini",
        _env_file=None,
    )
    assert cloud_no_key.AI_STT_PROVIDER == "inworld"
    assert cloud_no_key.inworld_configured is False
    assert cloud_no_key.gemini_configured is False

    with pytest.raises(ValidationError):
        Settings(ENV="test", GEMINI_TTS_VOICE="bad voice", _env_file=None)
    with pytest.raises(ValidationError):
        Settings(ENV="test", INWORLD_STT_LANGUAGE="hi IN", _env_file=None)


# --- Health ---------------------------------------------------------------


def test_health_voice_block_providers_and_no_secret(client, monkeypatch):
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "AI_LOCAL_VOICE_ENABLED", True)
    monkeypatch.setattr(settings, "AI_STT_PROVIDER", "inworld")
    monkeypatch.setattr(settings, "AI_VOICE_OUTPUT_PROVIDER", "inworld")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "INWORLD_API_KEY", None)
    monkeypatch.setattr(settings, "ELEVENLABS_API_KEY", None)
    response = client.get("/health")
    assert response.status_code == 200
    voice = response.json()["voice"]
    assert voice == {
        "enabled": True,
        "stt_provider": "inworld",
        "tts_provider": "inworld",
        "processing": "inworld",
        "inworld_configured": False,
        "elevenlabs_configured": False,
        "gemini_configured": False,
        "transcription_ready": False,
        "playback_ready": False,
    }
    assert "api_key" not in response.text.lower()

    monkeypatch.setattr(
        settings, "INWORLD_API_KEY", SecretStr("test-inworld-key-not-real")
    )
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key-not-real")
    monkeypatch.setattr(
        settings, "ELEVENLABS_API_KEY", SecretStr("test-elevenlabs-key-not-real")
    )
    response = client.get("/health")
    voice = response.json()["voice"]
    assert voice["inworld_configured"] is True
    assert voice["elevenlabs_configured"] is True
    assert voice["gemini_configured"] is True
    assert voice["transcription_ready"] is True
    assert voice["playback_ready"] is True
    assert "test-inworld-key-not-real" not in response.text
    assert "test-gemini-key-not-real" not in response.text
    assert "test-elevenlabs-key-not-real" not in response.text
    assert "api_key" not in response.text.lower()


# --- Voice jad fix: khamoshi, quota refund, cache, saaf code -------------


def test_gemini_no_speech_is_empty_transcript_not_503(client, auth_headers):
    """Khamoshi par 503 milta tha aur frontend wahi clip 6 baar
    dobara bhejta tha. Ab local/Inworld jaisa khaali transcript."""
    from shopping_ai.providers.base import ProviderError

    class Silent:
        async def transcribe(self, clip, *, language):
            raise ProviderError("GEMINI_STT_EMPTY")

        async def synthesize(self, text, *, language):
            return SimpleNamespace(format="wav", data=wav_bytes())

    use_engine(client, gemini_engine(provider=Silent()))
    result = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert result.status_code == 200, result.text
    assert result.json() == {
        "text": "",
        "confidence": None,
        "duration_seconds": None,
        "processing": "gemini",
    }


def test_failed_speech_call_refunds_daily_quota(client, auth_headers, monkeypatch):
    from app.config import get_settings

    fake = FakeGemini(fail=True)
    use_engine(client, gemini_engine(provider=fake))
    monkeypatch.setattr(get_settings(), "MAX_SPEECH_CALLS_PER_USER_PER_DAY", 1)

    failed = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert failed.status_code == 503
    # Nakami ne seema nahi khayi: wahi ek quota ab bhi uplabdh hai.
    fake.fail = False
    ok = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert ok.status_code == 200, ok.text
    limited = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "SPEECH_RATE_LIMITED"
    assert limited.headers.get("Retry-After")


def test_invalid_audio_and_cache_hit_do_not_burn_quota(
    client, auth_headers, monkeypatch
):
    from app.config import get_settings

    fake = FakeGemini()
    use_engine(client, gemini_engine(provider=fake))
    monkeypatch.setattr(get_settings(), "MAX_SPEECH_CALLS_PER_USER_PER_DAY", 1)

    bad = audio_payload(b"not an audio container at all........", "audio/wav")
    rejected = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=bad
    )
    assert rejected.status_code == 422
    assert fake.calls == []

    text = "Namaste, ye cache quota jaanch wali anokhi line hai"
    first = client.post(
        "/v1/ai/voice/synthesize", headers=auth_headers, json={"text": text}
    )
    assert first.status_code == 200, first.text
    # Wahi awaaz cache se: provider call nahi, quota bhi nahi.
    again = client.post(
        "/v1/ai/voice/synthesize", headers=auth_headers, json={"text": text}
    )
    assert again.status_code == 200, again.text
    assert again.json()["audio_base64"] == first.json()["audio_base64"]
    assert [call[0] for call in fake.calls] == ["synthesize"]
    other = client.post(
        "/v1/ai/voice/synthesize",
        headers=auth_headers,
        json={"text": "Ye doosri anokhi line hai quota jaanch ke liye"},
    )
    assert other.status_code == 429


def test_gemini_auth_error_is_not_configured_not_audio_failure(
    client, auth_headers
):
    from shopping_ai.providers.base import ProviderError

    class BadKey:
        async def transcribe(self, clip, *, language):
            raise ProviderError("GEMINI_SPEECH_AUTH_ERROR")

        async def synthesize(self, text, *, language):
            raise ProviderError("GEMINI_SPEECH_AUTH_ERROR")

    use_engine(client, gemini_engine(provider=BadKey()))
    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 503
    assert stt.json()["error"]["code"] == "GEMINI_STT_NOT_CONFIGURED"
    tts = client.post(
        "/v1/ai/voice/synthesize",
        headers=auth_headers,
        json={"text": "Namaste, ye auth jaanch wali anokhi line hai"},
    )
    assert tts.status_code == 503
    assert tts.json()["error"]["code"] == "GEMINI_TTS_NOT_CONFIGURED"


def test_bad_gemini_model_name_is_not_ready_not_422(client, auth_headers):
    """Galat model naam par status ready bolta tha aur har call
    INVALID_AUDIO 422 par girti thi."""
    from app.services.local_voice import LocalVoice

    use_engine(
        client,
        LocalVoice(
            True,
            "",
            output_provider="gemini",
            stt_provider="gemini",
            gemini_api_key="test-gemini-key-not-real",
            gemini_stt_model="bad/model",
        ),
    )
    body = client.get("/v1/ai/voice/status", headers=auth_headers).json()
    assert body["transcription_ready"] is False
    assert body["playback_ready"] is False
    stt = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert stt.status_code == 503
    assert stt.json()["error"]["code"] == "GEMINI_STT_NOT_CONFIGURED"


def test_inworld_rate_limit_is_labelled_429(client, auth_headers):
    def handler(request):
        return httpx.Response(429, json={"error": "slow down"})

    use_engine(client, inworld_engine(httpx.MockTransport(handler)))
    result = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert result.status_code == 429
    assert result.json()["error"]["code"] == "INWORLD_RATE_LIMITED"
    assert result.headers.get("Retry-After") == "60"


def test_too_long_transcript_is_422_not_retryable_503(client, auth_headers):
    class LongTalker:
        async def transcribe(self, clip, *, language):
            return SimpleNamespace(text="shabd " * 400, confidence=None)

        async def synthesize(self, text, *, language):
            return SimpleNamespace(format="wav", data=wav_bytes())

    use_engine(client, gemini_engine(provider=LongTalker()))
    result = client.post(
        "/v1/ai/voice/transcribe", headers=auth_headers, json=audio_payload()
    )
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "TRANSCRIPT_TOO_LONG"


def test_spoken_text_strips_markdown_keeps_words_and_numbers():
    from app.services.local_voice import LocalVoice

    spoken = LocalVoice._spoken_text(
        "## Jawab\n**Keemat** ₹1,499 hai, [Flipkart](https://example.test/x) par.\n"
        "- Size `42` milega"
    )
    assert spoken == "Jawab Keemat ₹1,499 hai, Flipkart par. Size 42 milega"
