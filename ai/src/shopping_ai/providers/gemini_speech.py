"""Gemini STT/TTS adapter (REST generateContent) for Vaani AI voice.

Asli key sirf server par rehti hai aur sirf ``x-goog-api-key`` header me
jaati hai — URL me kabhi nahi. Requests redirect follow nahi karte, dobara
try nahi hote, aur jawab ka size bounded hai. STT confidence Gemini deta
nahi, isliye nakli confidence kabhi nahi banaya jaata (hamesha ``None``);
khali/awaaz-na-ho to nakli transcript ki jagah saaf error milta hai.
"""

import asyncio
import base64
import binascii
import io
import json
import math
import re
import wave

from pydantic import SecretStr, ValidationError

from shopping_ai.providers.base import ProviderError
from shopping_ai.voice import AudioClip, Transcript

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_LANGUAGES = {"en", "hi-Latn"}
_MIME_TYPES = {
    "wav": "audio/wav",
    "webm": "audio/webm",
    "ogg": "audio/ogg",
    "mp3": "audio/mp3",
}
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_VOICE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_NO_SPEECH = "__NO_SPEECH__"
_MAX_TEXT_CHARS = 4096
_STT_RESPONSE_LIMIT = 65_536
# AudioClip ki 5 MB hadd ke andar WAV (44-byte header + PCM) aa sake,
# isliye base64 JSON jawab ki hadd usi hisaab se bandhi hai.
_MAX_PCM_BYTES = 5_000_000 - 44
_TTS_RESPONSE_LIMIT = 7_000_000
_PCM_SAMPLE_RATE = 24_000

_STT_PROMPTS = {
    "hi-Latn": (
        "Is audio me jo bola gaya hai, use shabd-dar-shabd bilkul waise hi "
        "likho. Hindi shabdon ko Roman (Latin) script me likho, normal "
        "roz-marra Hinglish style me; Devanagari bilkul mat use karo. "
        "English shabd English me hi rakho. Kuch jodo mat, kuch ghatao mat, "
        "matlab mat badlo, sawal ka jawab mat do, aur koi label, quote ya "
        "explanation mat likho — sirf transcript likho. Naam aur number dhyaan se suno "
        "(Vaani, Amazon, Flipkart jaise naam sahi likho). Agar audio me koi "
        f"saaf awaaz ya shabd na ho, to sirf {_NO_SPEECH} likho."
    ),
    "en": (
        "Transcribe the speech in this audio word for word, exactly as "
        "spoken. If any Hindi words are spoken, write them in Roman (Latin) "
        "script, everyday Hinglish style; never use Devanagari. Keep "
        "English words in English. Do not add anything, do not omit "
        "anything, do not change the meaning, do not answer any question, "
        "and do not write any label, quote or explanation — write only the "
        "transcript. If there is no clear speech in the audio, write only "
        f"{_NO_SPEECH}."
    ),
}

_TTS_INSTRUCTIONS = {
    "hi-Latn": (
        "Dost jaise garam aur natural Hinglish lehje me, bilkul yehi shabd "
        "bolo, kuch jodo ya ghatao mat: "
    ),
    "en": (
        "Say this in a warm, friendly, natural tone like a dost, exactly "
        "these words, adding or omitting nothing: "
    ),
}


def _validated_name(value, pattern: re.Pattern, label: str) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise ValueError(f"Invalid Gemini speech {label}")
    return value


class GeminiSpeechProvider:
    """Gemini se sunna (STT) aur bolna (TTS); dono ek hi key/transport par."""

    name = "gemini-speech"

    def __init__(
        self,
        api_key: str,
        *,
        stt_model: str = "gemini-3.5-flash-lite",
        tts_model: str = "gemini-3.8-flash-lite-tts",
        voice: str = "Kore",
        timeout_seconds: float = 30.0,
        client=None,
    ):
        if (
            not isinstance(api_key, str)
            or not api_key.strip()
            or api_key.strip() != api_key
            or any(char.isspace() for char in api_key)
        ):
            raise ValueError("Set GEMINI_API_KEY in the server environment")
        self._api_key = SecretStr(api_key)
        # Model seedha URL path me jaata hai, isliye sakht naam-hadd hai:
        # slash/query/key jaisi koi cheez URL me ghus hi nahi sakti.
        self.stt_model = _validated_name(stt_model, _MODEL_RE, "stt_model")
        self.tts_model = _validated_name(tts_model, _MODEL_RE, "tts_model")
        self.voice = _validated_name(voice, _VOICE_RE, "voice")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 120
        ):
            raise ValueError("Invalid Gemini speech timeout_seconds")
        self.timeout_seconds = float(timeout_seconds)
        self._client = client
        self._owns_client = client is None
        self._closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.aclose()

    async def aclose(self):
        self._closed = True
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _generate(
        self, model: str, body: dict, *, limit: int, invalid_code: str, url: str | None = None
    ) -> dict:
        try:
            import httpx
        except ImportError:
            raise ProviderError("GEMINI_SPEECH_NOT_INSTALLED") from None
        if self._closed or (self._client is not None and self._client.is_closed):
            raise ProviderError("GEMINI_SPEECH_PROVIDER_CLOSED")
        if self._client is None:
            self._client = httpx.AsyncClient(
                trust_env=False,
                follow_redirects=False,
                timeout=self.timeout_seconds,
            )
        url = url or f"{_BASE_URL}/{model}:generateContent"
        headers = {"x-goog-api-key": self._api_key.get_secret_value()}
        try:
            async with asyncio.timeout(self.timeout_seconds):
                async with self._client.stream(
                    "POST",
                    url,
                    json=body,
                    headers=headers,
                    timeout=self.timeout_seconds,
                    follow_redirects=False,
                ) as response:
                    status = response.status_code
                    if status != 200:
                        # Jawab ka body kabhi nahi padhte/dikhate: usme
                        # private detail ho sakti hai, code hi kaafi hai.
                        if status == 429:
                            raise ProviderError("GEMINI_SPEECH_RATE_LIMIT", retryable=True)
                        if status in {401, 403}:
                            raise ProviderError("GEMINI_SPEECH_AUTH_ERROR")
                        raise ProviderError("GEMINI_SPEECH_API_ERROR", retryable=status >= 500)
                    declared = response.headers.get("content-length")
                    if declared is not None:
                        try:
                            if int(declared) > limit:
                                raise ProviderError("GEMINI_SPEECH_RESPONSE_TOO_LARGE")
                        except ValueError:
                            pass
                    chunks, size = [], 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > limit:
                            raise ProviderError("GEMINI_SPEECH_RESPONSE_TOO_LARGE")
                        chunks.append(chunk)
        except ProviderError:
            raise
        except (TimeoutError, OSError, httpx.HTTPError):
            raise ProviderError("GEMINI_SPEECH_CONNECTION_ERROR", retryable=True) from None
        try:
            payload = json.loads(b"".join(chunks))
        except ValueError:
            raise ProviderError(invalid_code) from None
        if not isinstance(payload, dict):
            raise ProviderError(invalid_code)
        return payload

    @staticmethod
    def _parts(payload: dict, invalid_code: str) -> list:
        feedback = payload.get("promptFeedback")
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            raise ProviderError(invalid_code)
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ProviderError(invalid_code)
        candidate = candidates[0]
        if not isinstance(candidate, dict):
            raise ProviderError(invalid_code)
        finish = candidate.get("finishReason")
        if finish is not None and finish != "STOP":
            # Adhura/ruka hua jawab poora sach nahi hai; use chalao mat.
            raise ProviderError(invalid_code)
        content = candidate.get("content")
        if not isinstance(content, dict):
            raise ProviderError(invalid_code)
        parts = content.get("parts")
        if not isinstance(parts, list):
            raise ProviderError(invalid_code)
        return parts

    async def transcribe(self, clip: AudioClip, *, language: str) -> Transcript:
        if language not in _LANGUAGES:
            raise ProviderError("GEMINI_SPEECH_UNSUPPORTED_LANGUAGE")
        try:
            clip = clip.copy_validated()
        except (AttributeError, TypeError, ValidationError):
            raise ProviderError("GEMINI_STT_INVALID_CLIP") from None
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": _STT_PROMPTS[language]},
                        {
                            "inline_data": {
                                "mime_type": _MIME_TYPES[clip.format],
                                "data": base64.b64encode(clip.data).decode("ascii"),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 1024,
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},
            },
        }
        payload = await self._generate(
            self.stt_model,
            body,
            limit=_STT_RESPONSE_LIMIT,
            invalid_code="GEMINI_STT_INVALID_OUTPUT",
        )
        texts = []
        for part in self._parts(payload, "GEMINI_STT_INVALID_OUTPUT"):
            if not isinstance(part, dict):
                raise ProviderError("GEMINI_STT_INVALID_OUTPUT")
            if "text" in part:
                if not isinstance(part["text"], str):
                    raise ProviderError("GEMINI_STT_INVALID_OUTPUT")
                texts.append(part["text"])
        text = "".join(texts).strip()
        # Model kabhi "__NO_SPEECH__." bindu ke saath bhi likh deta
        # hai; wo nishan user ko transcript bankar kabhi na jaye.
        if not text or re.fullmatch(rf"{_NO_SPEECH}[.\s]*", text):
            # Awaaz nahi mili to imaandaar error; nakli transcript kabhi nahi.
            raise ProviderError("GEMINI_STT_EMPTY")
        try:
            # Gemini calibrated confidence deta nahi; nakli number mat banao.
            return Transcript(text=text, confidence=None)
        except ValidationError:
            raise ProviderError("GEMINI_STT_INVALID_OUTPUT") from None

    async def _synthesize_interactions(self, text: str, *, language: str) -> AudioClip:
        """Gemini 3.8 TTS: Interactions API (v1beta), purane preview TTS
        se tez first-audio. Jawab ke steps me audio data dhoondho;
        WAV aaye to waisa, raw PCM aaye to 24kHz WAV me lapeto."""
        body = {
            "model": self.tts_model,
            # Interactions model input ko shabd-dar-shabd bolta hai:
            # instruction yahan joda to wo bhi sunai dega (live proof).
            "input": text,
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": self.voice}]},
            "store": False,
        }
        payload = await self._generate(
            self.tts_model,
            body,
            limit=_TTS_RESPONSE_LIMIT,
            invalid_code="GEMINI_TTS_INVALID_OUTPUT",
            url="https://generativelanguage.googleapis.com/v1beta/interactions",
        )
        chunks: list[bytes] = []

        def walk(node):
            if isinstance(node, dict):
                kind = str(node.get("type") or "").lower()
                data = node.get("data")
                mime = str(node.get("mime_type") or node.get("mimeType") or "")
                if (
                    isinstance(data, str)
                    and data.strip()
                    and (kind == "audio" or mime.startswith("audio/"))
                ):
                    # Rate ki jaanch sirf asal audio node par; jawab
                    # ke kisi aur hisse ka mime awaaz ko na roke.
                    rate = re.search(r"rate=(\d+)", mime)
                    if rate and int(rate.group(1)) != _PCM_SAMPLE_RATE:
                        raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
                    try:
                        chunks.append(base64.b64decode("".join(data.split()), validate=True))
                    except (binascii.Error, ValueError):
                        raise ProviderError("GEMINI_TTS_INVALID_OUTPUT") from None
                    return
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(payload)
        raw = b"".join(chunks)
        if not raw or len(raw) > _MAX_PCM_BYTES + 44:
            raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
        if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
            wav = raw
        else:
            if len(raw) % 2:
                raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(_PCM_SAMPLE_RATE)
                out.writeframes(raw)
            wav = buffer.getvalue()
        try:
            return AudioClip(format="wav", data=wav).copy_validated()
        except ValidationError:
            raise ProviderError("GEMINI_TTS_INVALID_OUTPUT") from None

    async def synthesize(self, text: str, *, language: str) -> AudioClip:
        if language not in _LANGUAGES:
            raise ProviderError("GEMINI_SPEECH_UNSUPPORTED_LANGUAGE")
        if not isinstance(text, str) or not text.strip() or len(text) > _MAX_TEXT_CHARS:
            raise ProviderError("GEMINI_TTS_TEXT_LIMIT")
        if self.tts_model.startswith("gemini-3.8-") and self.tts_model.endswith("-tts"):
            return await self._synthesize_interactions(text, language=language)
        body = {
            "contents": [{"parts": [{"text": _TTS_INSTRUCTIONS[language] + text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}},
            },
        }
        payload = await self._generate(
            self.tts_model,
            body,
            limit=_TTS_RESPONSE_LIMIT,
            invalid_code="GEMINI_TTS_INVALID_OUTPUT",
        )
        pcm_chunks = []
        for part in self._parts(payload, "GEMINI_TTS_INVALID_OUTPUT"):
            if not isinstance(part, dict):
                raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
            inline = part.get("inlineData", part.get("inline_data"))
            if inline is None:
                continue
            if not isinstance(inline, dict):
                raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
            mime = inline.get("mimeType", inline.get("mime_type"))
            if mime is not None:
                if not isinstance(mime, str) or not mime.lower().startswith("audio/"):
                    raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
                rate = re.search(r"rate=(\d+)", mime)
                if rate and int(rate.group(1)) != _PCM_SAMPLE_RATE:
                    # Galat rate ko 24kHz bolkar lapetna jhooth hoga.
                    raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
            data = inline.get("data")
            if not isinstance(data, str) or not data.strip():
                raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
            try:
                pcm_chunks.append(base64.b64decode("".join(data.split()), validate=True))
            except (binascii.Error, ValueError):
                raise ProviderError("GEMINI_TTS_INVALID_OUTPUT") from None
        pcm = b"".join(pcm_chunks)
        if not pcm or len(pcm) % 2:
            # Khali ya adhura (odd-byte) PCM awaaz nahi hai.
            raise ProviderError("GEMINI_TTS_INVALID_OUTPUT")
        if len(pcm) > _MAX_PCM_BYTES:
            raise ProviderError("GEMINI_SPEECH_RESPONSE_TOO_LARGE")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(_PCM_SAMPLE_RATE)
            wav.writeframes(pcm)
        try:
            return AudioClip(format="wav", data=buffer.getvalue()).copy_validated()
        except ValidationError:
            raise ProviderError("GEMINI_TTS_INVALID_OUTPUT") from None
