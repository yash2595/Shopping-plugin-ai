"""Gemini STT/TTS adapter: fake httpx transport, asli key/network kabhi nahi."""

import asyncio
import base64
import io
import json
import wave

import pytest

from shopping_ai.providers.base import ProviderError
from shopping_ai.providers.gemini_speech import GeminiSpeechProvider
from shopping_ai.voice import AudioClip

httpx = pytest.importorskip("httpx")

FAKE_KEY = "fake-test-key-not-real"
PCM = b"\x01\x00\xff\x7f\x00\x80\x10\x00" * 12


def provider(handler, **kwargs):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GeminiSpeechProvider(FAKE_KEY, client=client, **kwargs), client


def text_payload(text):
    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": [{"text": text}]},
                "finishReason": "STOP",
            }
        ]
    }


def audio_payload(pcm=PCM, mime="audio/L16;codec=pcm;rate=24000"):
    return {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": mime,
                                "data": base64.b64encode(pcm).decode("ascii"),
                            }
                        }
                    ]
                },
                "finishReason": "STOP",
            }
        ]
    }


@pytest.mark.parametrize("key", ["", "   ", None, 42, "key with space", "key\nline"])
def test_constructor_bina_key_fail_hota_hai(key):
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiSpeechProvider(key)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"stt_model": "model/with/slash"},
        {"tts_model": "model?key=leak"},
        {"stt_model": ""},
        {"voice": ""},
        {"voice": "Kore Voice"},
        {"timeout_seconds": 0},
        {"timeout_seconds": -1},
        {"timeout_seconds": float("inf")},
        {"timeout_seconds": True},
    ],
)
def test_constructor_galat_config_fail_hota_hai(kwargs):
    with pytest.raises(ValueError):
        GeminiSpeechProvider(FAKE_KEY, **kwargs)


def test_defaults_interface_ke_hain():
    speech = GeminiSpeechProvider(FAKE_KEY)
    assert speech.stt_model == "gemini-3.5-flash-lite"
    assert speech.tts_model == "gemini-3.8-flash-lite-tts"
    assert speech.voice == "Kore"
    assert speech.timeout_seconds == 30.0
    assert FAKE_KEY not in repr(speech)


def test_stt_sahi_transcript_key_header_me_url_me_nahi():
    seen = {}
    clip_data = b"fake-webm-audio-bytes"

    def handler(request):
        seen["request"] = request
        return httpx.Response(200, json=text_payload("  mujhe kaale shoes chahiye  "))

    async def scenario():
        speech, client = provider(handler)
        async with client:
            transcript = await speech.transcribe(
                AudioClip(format="webm", data=clip_data), language="hi-Latn"
            )
        assert transcript.text == "mujhe kaale shoes chahiye"
        assert transcript.confidence is None
        request = seen["request"]
        assert str(request.url) == (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-3.5-flash-lite:generateContent"
        )
        assert FAKE_KEY not in str(request.url)
        assert request.headers["x-goog-api-key"] == FAKE_KEY
        body = json.loads(request.content)
        parts = body["contents"][0]["parts"]
        assert "shabd-dar-shabd" in parts[0]["text"]
        assert "Roman" in parts[0]["text"] and "sirf transcript" in parts[0]["text"]
        assert parts[1]["inline_data"]["mime_type"] == "audio/webm"
        assert base64.b64decode(parts[1]["inline_data"]["data"]) == clip_data

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "format,mime",
    [
        ("wav", "audio/wav"),
        ("webm", "audio/webm"),
        ("ogg", "audio/ogg"),
        ("mp3", "audio/mp3"),
    ],
)
def test_stt_mime_map(format, mime):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=text_payload("hello"))

    async def scenario():
        speech, client = provider(handler)
        async with client:
            await speech.transcribe(AudioClip(format=format, data=b"abc"), language="en")
        inline = seen["body"]["contents"][0]["parts"][1]["inline_data"]
        assert inline["mime_type"] == mime

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "payload",
    [
        text_payload(""),
        text_payload("   "),
        text_payload("__NO_SPEECH__"),
        text_payload("__NO_SPEECH__."),
        {"candidates": [{"content": {"parts": []}, "finishReason": "STOP"}]},
    ],
)
def test_stt_khali_par_imaandaar_empty_error(payload):
    async def scenario():
        speech, client = provider(lambda _: httpx.Response(200, json=payload))
        async with client:
            with pytest.raises(ProviderError) as caught:
                await speech.transcribe(AudioClip(format="wav", data=b"abc"), language="hi-Latn")
        assert caught.value.code == "GEMINI_STT_EMPTY"
        assert caught.value.retryable is False

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"candidates": "nope"}),
        httpx.Response(200, json=text_payload("x" * 2001)),
        httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "adhura"}]},
                        "finishReason": "MAX_TOKENS",
                    }
                ]
            },
        ),
        httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": 42}]}}]}),
    ],
)
def test_stt_galat_jawab_invalid_output(response):
    async def scenario():
        speech, client = provider(lambda _: response)
        async with client:
            with pytest.raises(ProviderError) as caught:
                await speech.transcribe(AudioClip(format="wav", data=b"abc"), language="en")
        assert caught.value.code == "GEMINI_STT_INVALID_OUTPUT"
        assert caught.value.retryable is False

    asyncio.run(scenario())


def test_tts_wav_header_sahi_aur_request_shape():
    seen = {}

    def handler(request):
        seen["request"] = request
        return httpx.Response(200, json=audio_payload())

    async def scenario():
        speech, client = provider(handler, tts_model="gemini-2.5-flash-preview-tts")
        async with client:
            clip = await speech.synthesize("Bhai, shoes mil gaye!", language="hi-Latn")
        assert clip.format == "wav"
        assert clip.data[:4] == b"RIFF" and clip.data[8:12] == b"WAVE"
        assert len(clip.data) == 44 + len(PCM)
        with wave.open(io.BytesIO(clip.data), "rb") as wav:
            assert wav.getnchannels() == 1
            assert wav.getsampwidth() == 2
            assert wav.getframerate() == 24000
            assert wav.readframes(wav.getnframes()) == PCM
        request = seen["request"]
        assert str(request.url) == (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.5-flash-preview-tts:generateContent"
        )
        assert FAKE_KEY not in str(request.url)
        assert request.headers["x-goog-api-key"] == FAKE_KEY
        body = json.loads(request.content)
        assert body["generationConfig"]["responseModalities"] == ["AUDIO"]
        voice = body["generationConfig"]["speechConfig"]["voiceConfig"]
        assert voice["prebuiltVoiceConfig"]["voiceName"] == "Kore"
        spoken = body["contents"][0]["parts"][0]["text"]
        assert "Hinglish lehje" in spoken
        assert spoken.endswith("Bhai, shoes mil gaye!")

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "payload",
    [
        {},
        text_payload("main bol nahi sakta"),
        audio_payload(pcm=b""),
        audio_payload(pcm=b"\x01\x02\x03"),
        audio_payload(mime="audio/L16;codec=pcm;rate=16000"),
        audio_payload(mime="text/plain"),
        {
            "candidates": [
                {"content": {"parts": [{"inlineData": {"mimeType": "audio/L16", "data": "!!!"}}]}}
            ]
        },
        {
            "candidates": [
                {
                    "content": {"parts": [{"inlineData": {"mimeType": "audio/L16", "data": ""}}]},
                    "finishReason": "STOP",
                }
            ]
        },
    ],
)
def test_tts_galat_adhura_jawab_invalid_output(payload):
    async def scenario():
        speech, client = provider(lambda _: httpx.Response(200, json=payload))
        async with client:
            with pytest.raises(ProviderError) as caught:
                await speech.synthesize("hello", language="en")
        assert caught.value.code == "GEMINI_TTS_INVALID_OUTPUT"
        assert caught.value.retryable is False

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "status,code,retryable",
    [
        (429, "GEMINI_SPEECH_RATE_LIMIT", True),
        (401, "GEMINI_SPEECH_AUTH_ERROR", False),
        (403, "GEMINI_SPEECH_AUTH_ERROR", False),
        (500, "GEMINI_SPEECH_API_ERROR", True),
        (400, "GEMINI_SPEECH_API_ERROR", False),
        (302, "GEMINI_SPEECH_API_ERROR", False),
    ],
)
def test_http_error_mapping_redirect_follow_nahi_detail_nahi(status, code, retryable):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            status,
            text="private detail",
            headers={"location": "https://evil.example/steal"},
        )

    async def scenario():
        speech, client = provider(handler)
        async with client:
            with pytest.raises(ProviderError) as caught:
                await speech.transcribe(AudioClip(format="wav", data=b"abc"), language="en")
        assert caught.value.code == code
        assert caught.value.retryable is retryable
        assert "private detail" not in str(caught.value)
        assert FAKE_KEY not in str(caught.value)
        assert len(calls) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("private"), httpx.ReadTimeout("private")],
)
def test_timeout_connection_retryable(error):
    def handler(request):
        raise error

    async def scenario():
        speech, client = provider(handler)
        async with client:
            with pytest.raises(ProviderError) as caught:
                await speech.synthesize("hello", language="en")
        assert caught.value.code == "GEMINI_SPEECH_CONNECTION_ERROR"
        assert caught.value.retryable is True
        assert "private" not in str(caught.value)

    asyncio.run(scenario())


def test_language_text_clip_hadd_bina_request():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=text_payload("hello"))

    async def scenario():
        speech, client = provider(handler)
        async with client:
            clip = AudioClip(format="wav", data=b"abc")
            for language in ("hi", "ur", "", "en-US"):
                with pytest.raises(ProviderError) as caught:
                    await speech.transcribe(clip, language=language)
                assert caught.value.code == "GEMINI_SPEECH_UNSUPPORTED_LANGUAGE"
                with pytest.raises(ProviderError) as caught:
                    await speech.synthesize("hello", language=language)
                assert caught.value.code == "GEMINI_SPEECH_UNSUPPORTED_LANGUAGE"
            for text in ("", "   ", "x" * 4097):
                with pytest.raises(ProviderError) as caught:
                    await speech.synthesize(text, language="en")
                assert caught.value.code == "GEMINI_TTS_TEXT_LIMIT"
            with pytest.raises(ProviderError) as caught:
                await speech.transcribe(object(), language="en")
            assert caught.value.code == "GEMINI_STT_INVALID_CLIP"
        assert not calls

    asyncio.run(scenario())


def test_bada_jawab_bounded():
    async def scenario():
        speech, client = provider(lambda _: httpx.Response(200, content=b"x" * 65_537))
        async with client:
            with pytest.raises(ProviderError) as caught:
                await speech.transcribe(AudioClip(format="wav", data=b"abc"), language="en")
        assert caught.value.code == "GEMINI_SPEECH_RESPONSE_TOO_LARGE"

    asyncio.run(scenario())


def test_injected_client_band_nahi_hota_provider_band_hota_hai():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=text_payload("hello"))

    async def scenario():
        speech, client = provider(handler)
        async with client:
            await speech.aclose()
            assert not client.is_closed
            with pytest.raises(ProviderError) as caught:
                await speech.transcribe(AudioClip(format="wav", data=b"abc"), language="en")
            assert caught.value.code == "GEMINI_SPEECH_PROVIDER_CLOSED"
        assert not calls

    asyncio.run(scenario())


def test_deadline_par_retryable_connection_error():
    async def handler(request):
        await asyncio.sleep(1)
        return httpx.Response(200, json=text_payload("der se"))

    async def scenario():
        speech, client = provider(handler, timeout_seconds=0.05)
        async with client:
            with pytest.raises(ProviderError) as caught:
                await speech.transcribe(AudioClip(format="wav", data=b"abc"), language="en")
        assert caught.value.code == "GEMINI_SPEECH_CONNECTION_ERROR"
        assert caught.value.retryable is True

    asyncio.run(scenario())


def test_apna_client_trust_env_bina_redirect_bina_banta_hai(monkeypatch):
    seen = {}
    real_client = httpx.AsyncClient

    def factory(**kwargs):
        seen.update(kwargs)
        return real_client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=audio_payload()))
        )

    monkeypatch.setattr(httpx, "AsyncClient", factory)

    async def scenario():
        async with GeminiSpeechProvider(FAKE_KEY) as speech:
            clip = await speech.synthesize("hello", language="en")
            assert clip.format == "wav"
            owned = speech._client
        assert owned.is_closed

    asyncio.run(scenario())
    assert seen["trust_env"] is False
    assert seen["follow_redirects"] is False
    assert seen["timeout"] == 30.0


def test_tts_38_interactions_api_tez_raasta():
    seen = {}

    def handler(request):
        seen["request"] = request
        return httpx.Response(
            200,
            json={
                "steps": [
                    {
                        "type": "model_output",
                        "content": [
                            {
                                "type": "audio",
                                "mime_type": "audio/L16;rate=24000",
                                "data": base64.b64encode(PCM).decode("ascii"),
                            }
                        ],
                    }
                ]
            },
        )

    async def scenario():
        speech, client = provider(handler)
        async with client:
            clip = await speech.synthesize("Namaste, main Vaani hoon.", language="hi-Latn")
        assert clip.data[:4] == b"RIFF" and len(clip.data) == 44 + len(PCM)
        request = seen["request"]
        assert str(request.url) == "https://generativelanguage.googleapis.com/v1beta/interactions"
        assert FAKE_KEY not in str(request.url)
        body = json.loads(request.content)
        assert body["model"] == "gemini-3.8-flash-lite-tts"
        assert body["response_format"] == {"type": "audio"}
        assert body["generation_config"]["speech_config"] == [{"voice": "Kore"}]
        assert body["store"] is False
        assert body["input"] == "Namaste, main Vaani hoon."

    asyncio.run(scenario())
