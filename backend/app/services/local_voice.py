"""Bounded voice input/output: Gemini primary STT/TTS, Inworld/
ElevenLabs optional cloud adapter, aur local Whisper/Windows raasta.

No recording, model downloads, shell interpolation or audio persistence.
Inworld STT audio aur Inworld TTS reply text uske fixed HTTPS endpoint
(api.inworld.ai) par bhejte hain; Gemini provider
(shopping_ai.providers.gemini_speech) lazy import hota hai. Key ya
module na ho to bhi app chalti hai, voice status imaandaar not-ready
dikhata hai aur endpoint 503 deta hai — nakli success ya chupke doosre
provider par fallback kabhi nahi. Cloud provider chuna ho to audio/
jawab-text us cloud jata hai; ye operator ka explicit chunav hai
(AI_STT_PROVIDER / AI_VOICE_OUTPUT_PROVIDER), code default local hai
aur .env.example ka primary setup Inworld hai.
"""

import asyncio
import base64
import io
import hashlib
import json
import math
import os
import re
import subprocess
import logging
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class VoiceStatus(BaseModel):
    enabled: bool
    transcription_ready: bool
    playback_ready: bool
    # processing ka matlab: "local" sab local; "inworld"/"gemini"
    # sunna ya bolna (ya dono) usi ek cloud par, doosra hissa local
    # ya wahi cloud; "hybrid" local sunna + Inworld bolna (purana
    # matlab) ya do alag cloud (inworld+gemini). Kaunsa hissa kahan
    # hai, ye stt_provider/output_provider hamesha saaf batate hain.
    processing: Literal["local", "hybrid", "gemini", "inworld", "elevenlabs"] = "local"
    stt_provider: Literal["local", "gemini", "inworld", "elevenlabs"] = "local"
    output_provider: Literal["windows", "gemini", "inworld", "elevenlabs"] = "windows"
    voice_name: str = "Windows installed voice"
    # Server TTS abhi provider rate-limit par hai (asal 429 mila tha):
    # status "ready" ka jhooth na bole, frontend local awaaz lega.
    playback_rate_limited: bool = False


class VoiceAudio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio_base64: str = Field(min_length=1, max_length=1280000)
    content_type: Literal["audio/webm", "audio/wav", "audio/ogg"]


class VoiceText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=600)


class TranscriptRead(BaseModel):
    text: str
    # Confidence/duration jo provider asal me de wahi jayega. Gemini
    # transcript confidence nahi deta, Inworld jawab me mile to hi
    # aata hai, aur cloud raaston par hum audio decode karke duration
    # nahi naapte — isliye na mile to imaandaari se null, nakli 0 ya
    # 1 kabhi nahi. Frontend ko null ko "confidence uplabdh nahi"
    # samajhna hoga (unclear wala floor sirf asal number par lage),
    # warna cloud transcript galti se unclear mana jayega.
    confidence: float | None
    duration_seconds: float | None
    processing: Literal["local", "gemini", "inworld", "elevenlabs"] = "local"


class SpeechRead(BaseModel):
    audio_base64: str
    content_type: Literal["audio/wav"] = "audio/wav"
    processing: Literal["local", "gemini", "inworld", "elevenlabs"] = "local"


# Constant executable code; untrusted text enters only through JSON stdin and Speak,
# never through an interpolated command, SSML, a file path or a shell expression.
WINDOWS_WAV = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$stream = [IO.MemoryStream]::new()
try {
  $voices = @($synth.GetInstalledVoices() | Where-Object { $_.Enabled })
  if (!$voices.Length) { throw 'No installed voice' }
  $preferred = $voices | Where-Object { $_.VoiceInfo.Culture.Name -like 'hi-*' } | Select-Object -First 1
  if (!$preferred) { $preferred = $voices | Where-Object { $_.VoiceInfo.Name -like '*David*' } | Select-Object -First 1 }
  if ($preferred) { $synth.SelectVoice($preferred.VoiceInfo.Name) }
  $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
  $synth.SetOutputToAudioStream($stream, $format)
  $synth.Rate = 1
  $synth.Volume = 100
  $synth.Speak([string]$request.text)
  $synth.SetOutputToNull()
  # SetOutputToAudioStream returns PCM, so add an explicit standard WAV header.
  $pcm = $stream.ToArray()
  $wav = [IO.MemoryStream]::new()
  $writer = [IO.BinaryWriter]::new($wav)
  $writer.Write([Text.Encoding]::ASCII.GetBytes('RIFF')); $writer.Write([int](36 + $pcm.Length))
  $writer.Write([Text.Encoding]::ASCII.GetBytes('WAVEfmt ')); $writer.Write([int]16)
  $writer.Write([int16]1); $writer.Write([int16]1); $writer.Write([int]16000); $writer.Write([int]32000)
  $writer.Write([int16]2); $writer.Write([int16]16); $writer.Write([Text.Encoding]::ASCII.GetBytes('data')); $writer.Write([int]$pcm.Length); $writer.Write($pcm)
  [Console]::Write([Convert]::ToBase64String($wav.ToArray()))
  $writer.Dispose(); $wav.Dispose()
} finally { $synth.Dispose(); $stream.Dispose() }
"""


_TTS_CACHE: dict[str, bytes] = {}
logger = logging.getLogger(__name__)


class LocalVoice:
    def __init__(
        self,
        enabled: bool,
        model_path: str,
        output_provider="windows",
        api_key="",
        voice_id="",
        voice_name="Aarav",
        model_id="inworld-tts-2",
        *,
        stt_provider="local",
        gemini_api_key="",
        gemini_stt_model="gemini-3.5-flash-lite",
        gemini_tts_model="gemini-3.8-flash-lite-tts",
        gemini_tts_voice="Kore",
        # STT/TTS aam taur par 2-6s me ho jata hai. 90s ki hadd par
        # atki call capacity slot pakde rehti thi aur frontend ki
        # dobara-koshish usi ke peeche lag jati thi; 30s kaafi hai
        # (config GEMINI_SPEECH_TIMEOUT_SECONDS se badal sakte ho).
        gemini_timeout_seconds=30.0,
        gemini_min_interval_seconds=0.0,
        gemini_provider=None,
        gemini_provider_factory=None,
        inworld_stt_model="inworld/inworld-stt-1.5",
        inworld_stt_language="hi-IN",
        inworld_transport=None,
        elevenlabs_api_key="",
        elevenlabs_voice_id="",
        elevenlabs_stt_model="scribe_v1",
        elevenlabs_tts_model="eleven_multilingual_v2",
        elevenlabs_transport=None,
    ):
        self.enabled, self.model_path = enabled, model_path
        self.output_provider, self.api_key = output_provider, api_key
        self.voice_id, self.voice_name, self.model_id = voice_id, voice_name, model_id
        self.stt_provider = stt_provider
        # Key sirf server .env se aati hai (router config se deta hai);
        # yahan store hoti hai par status/health/log me kabhi nahi jati.
        self.gemini_api_key = gemini_api_key or ""
        self.gemini_stt_model = gemini_stt_model
        self.gemini_tts_model = gemini_tts_model
        self.gemini_tts_voice = gemini_tts_voice
        self.gemini_timeout_seconds = gemini_timeout_seconds
        # Free tier pacing (config se 4s default): call shuru hone
        # ke beech antar, taaki 15 request/minute seema na toote.
        self.gemini_min_interval_seconds = gemini_min_interval_seconds
        self._gemini_pace_lock = asyncio.Lock()
        self._gemini_last_call_at = 0.0
        self._tts_rate_limited_until = 0.0
        # Tests fake provider/factory de sakte hain; asal raaste me
        # provider pehli Gemini call par lazy banta hai.
        self._gemini_provider = gemini_provider
        self._gemini_provider_factory = gemini_provider_factory
        self._gemini_import_ok: bool | None = None
        self.inworld_stt_model = inworld_stt_model
        self.inworld_stt_language = inworld_stt_language
        # Tests fake httpx transport de sakte hain; asal raaste me
        # None hai aur fixed https://api.inworld.ai par call jati hai.
        self.inworld_transport = inworld_transport
        # ElevenLabs key sirf server .env se; status/health/log me
        # kabhi nahi jati, sirf xi-api-key header me fixed origin par.
        self.elevenlabs_api_key = elevenlabs_api_key or ""
        self.elevenlabs_voice_id = elevenlabs_voice_id or ""
        self.elevenlabs_stt_model = elevenlabs_stt_model
        self.elevenlabs_tts_model = elevenlabs_tts_model
        self.elevenlabs_transport = elevenlabs_transport
        self.voice_verified = False
        self.model = None
        self.model_lock = threading.Lock()
        # Sunna aur bolna alag kataar me: jawab ki awaaz bante samay
        # (frontend agla tukda pehle se banata hai) user beech me
        # bole to uski baat TTS ke peeche atki na rahe. Gemini call
        # shuru hone ka antar pace lock se bandha hai, isliye kul
        # provider bojh phir bhi seemit rehta hai.
        self.capacity = asyncio.Semaphore(3)
        self._capacities = {
            "stt": asyncio.Semaphore(2),
            "tts": asyncio.Semaphore(2),
        }

    @property
    def gemini_configured(self) -> bool:
        """Gemini key set hai ya nahi (key kabhi nahi, sirf bool)."""
        return bool(self.gemini_api_key.strip())

    @property
    def inworld_configured(self) -> bool:
        """Inworld key set hai ya nahi (key kabhi nahi, sirf bool)."""
        return bool(self.api_key.strip())

    @property
    def elevenlabs_configured(self) -> bool:
        """ElevenLabs key set hai ya nahi (key kabhi nahi, sirf bool)."""
        return bool(self.elevenlabs_api_key.strip())

    # Provider ke naam-hadd wahi jo shopping_ai.providers.gemini_speech
    # lagata hai. Yahan pehle jaanchne se status imaandaar not-ready
    # dikhata hai; pehle status ready bolta tha aur har voice call
    # INVALID_AUDIO/INVALID_SPEECH_TEXT 422 par girti thi, kyunki
    # provider bante samay ValueError uthta tha.
    _GEMINI_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
    _GEMINI_VOICE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

    def _gemini_config_valid(self) -> bool:
        key = self.gemini_api_key
        return (
            bool(key.strip())
            and key.strip() == key
            and not any(char.isspace() for char in key)
            and bool(self._GEMINI_MODEL_RE.match(self.gemini_stt_model or ""))
            and bool(self._GEMINI_MODEL_RE.match(self.gemini_tts_model or ""))
            and bool(self._GEMINI_VOICE_RE.match(self.gemini_tts_voice or ""))
        )

    def _gemini_ready(self) -> bool:
        """Gemini asal me chal sakta hai ya nahi: injected provider/
        factory ho, ya sahi roop ki key/model/voice ke saath provider
        module import ho jaye. Na bane to ready imaandaari se False."""
        if self._gemini_provider is not None or self._gemini_provider_factory is not None:
            return True
        if not self._gemini_config_valid():
            return False
        if self._gemini_import_ok is None:
            try:
                from shopping_ai.providers.gemini_speech import (  # noqa: F401
                    GeminiSpeechProvider,
                )

                self._gemini_import_ok = True
            except Exception:
                self._gemini_import_ok = False
        return self._gemini_import_ok

    def _build_gemini_provider(self):
        if self._gemini_provider is not None:
            return self._gemini_provider
        if self._gemini_provider_factory is not None:
            factory = self._gemini_provider_factory
        elif self.gemini_configured:
            # Lazy import: bina provider module ke app/status chalte
            # hain; import sirf asal Gemini call par hota hai.
            from shopping_ai.providers.gemini_speech import GeminiSpeechProvider

            factory = GeminiSpeechProvider
        else:
            raise RuntimeError("GEMINI_NOT_CONFIGURED")
        try:
            self._gemini_provider = factory(
                self.gemini_api_key.strip(),
                stt_model=self.gemini_stt_model,
                tts_model=self.gemini_tts_model,
                voice=self.gemini_tts_voice,
                timeout_seconds=self.gemini_timeout_seconds,
            )
        except ValueError:
            # Config galat hai, user ka audio/text nahi: router ko
            # NOT_CONFIGURED mile, INVALID_AUDIO jhooth nahi.
            raise RuntimeError("GEMINI_NOT_CONFIGURED") from None
        return self._gemini_provider

    def status(self):
        gemini_ready = self._gemini_ready()
        if self.stt_provider == "gemini":
            transcription_ready = self.enabled and gemini_ready
        elif self.stt_provider == "inworld":
            transcription_ready = self.enabled and self.inworld_configured
        elif self.stt_provider == "elevenlabs":
            transcription_ready = self.enabled and self.elevenlabs_configured
        else:
            transcription_ready = (
                self.enabled
                and bool(self.model_path)
                and (Path(self.model_path) / "model.bin").is_file()
            )
        if self.output_provider == "inworld":
            playback_ready = self.enabled and self.inworld_configured
        elif self.output_provider == "gemini":
            playback_ready = self.enabled and gemini_ready
        elif self.output_provider == "elevenlabs":
            # Bolne ke liye key ke saath voice id bhi chahiye.
            playback_ready = (
                self.enabled
                and self.elevenlabs_configured
                and bool(self.elevenlabs_voice_id.strip())
            )
        else:
            playback_ready = self.enabled and os.name == "nt"
        cloud = {
            provider
            for provider in (self.stt_provider, self.output_provider)
            if provider in {"gemini", "inworld", "elevenlabs"}
        }
        if not cloud:
            processing = "local"
        elif cloud == {"inworld"} and self.stt_provider == "local":
            processing = "hybrid"  # Purana matlab: local sunna + Inworld bolna.
        elif len(cloud) == 1:
            processing = cloud.pop()
        else:
            processing = "hybrid"  # Do alag cloud provider.
        if self.output_provider == "inworld":
            voice_name = self.voice_name
        elif self.output_provider == "gemini":
            voice_name = f"Gemini {self.gemini_tts_voice}"
        elif self.output_provider == "elevenlabs":
            voice_name = (
                f"ElevenLabs {self.elevenlabs_voice_id}"
                if self.elevenlabs_voice_id.strip()
                else "ElevenLabs voice"
            )
        else:
            voice_name = "Windows installed voice"
        return VoiceStatus(
            enabled=self.enabled,
            transcription_ready=transcription_ready,
            playback_ready=playback_ready,
            processing=processing,
            stt_provider=self.stt_provider,
            output_provider=self.output_provider,
            voice_name=voice_name,
            playback_rate_limited=(
                self.output_provider == "gemini"
                and time.monotonic() < self._tts_rate_limited_until
            ),
        )

    async def _acquire_capacity(self, kind=None):
        # Overlap par turant fail karke galat wajah dene ki jagah
        # queue me ruko; phir bhi na mile to saaf VOICE_BUSY.
        semaphore = self._capacities.get(kind, self.capacity)
        try:
            await asyncio.wait_for(semaphore.acquire(), timeout=15)
        except TimeoutError:
            raise RuntimeError("VOICE_BUSY") from None
        return semaphore

    async def run(self, function, *args, kind=None):
        semaphore = await self._acquire_capacity(kind)
        task = asyncio.create_task(asyncio.to_thread(function, *args))

        def release(done):
            semaphore.release()
            if not done.cancelled():
                done.exception()  # Consume late exceptions after a disconnected client.

        task.add_done_callback(release)
        return await asyncio.wait_for(asyncio.shield(task), timeout=120)

    async def run_async(self, factory, *, kind=None):
        """Gemini jaisi async call ke liye wahi capacity aur 120s
        seema jo thread wale run() me hai; kind="stt"/"tts" se sunne
        aur bolne ki kataar alag rehti hai."""
        semaphore = await self._acquire_capacity(kind)
        task = asyncio.create_task(factory())

        def release(done):
            semaphore.release()
            if not done.cancelled():
                done.exception()  # Consume late exceptions after a disconnected client.

        task.add_done_callback(release)
        return await asyncio.wait_for(asyncio.shield(task), timeout=120)

    @staticmethod
    def _decode_audio(data: VoiceAudio) -> bytes:
        """Dono STT raaston (local/Gemini) par ek jaisi size/container
        jaanch: galat base64, seema se bahar size, ya content_type se
        na milta container provider tak jata hi nahi."""
        raw = base64.b64decode(data.audio_base64, validate=True)
        if not 44 <= len(raw) <= 960000:
            raise ValueError("INVALID_AUDIO_SIZE")
        signatures = {
            "audio/webm": b"\x1aE\xdf\xa3",
            "audio/wav": b"RIFF",
            "audio/ogg": b"OggS",
        }
        if not raw.startswith(signatures[data.content_type]):
            raise ValueError("INVALID_AUDIO_CONTAINER")
        return raw

    @classmethod
    def validate_audio(cls, data: VoiceAudio) -> None:
        """Quota ginne se pehle wahi jaanch jo provider raaste par
        hoti hai: galat recording roz ki seema na khaye."""
        raw = cls._decode_audio(data)
        if data.content_type == "audio/wav" and raw[8:12] != b"WAVE":
            raise ValueError("INVALID_AUDIO_CONTAINER")

    @staticmethod
    def _spoken_text(text: str) -> str:
        """Jawab screen ke liye markdown me ho sakta hai; awaaz me
        '**' ya link ka pata padhna galat hai. Sirf nishan hatao,
        shabd/ank/naam bilkul wahi rakho."""
        spoken = re.sub(r"\[([^\]]{1,200})\]\([^)]{0,500}\)", r"\1", text)
        spoken = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", spoken)
        spoken = re.sub(r"(?m)^\s*[-*+]\s+", "", spoken)
        spoken = spoken.replace("**", "").replace("__", "").replace("`", "")
        return " ".join(spoken.split())

    def _tts_cache_key(self, text: str, language: str) -> str:
        if len(text) > 300:
            return ""
        return hashlib.sha256(
            f"v2|{self.gemini_tts_model}|{self.gemini_tts_voice}|{language}|{text}".encode()
        ).hexdigest()

    def cached_gemini_speech(self, data: VoiceText, language="hi-Latn"):
        """Cache hit par provider call hi nahi hoti, isliye router
        ise quota ginne se pehle pooch sakta hai. Cache miss = None."""
        cache_key = self._tts_cache_key(self._spoken_text(data.text), language)
        cached = _TTS_CACHE.get(cache_key) if cache_key else None
        if not cached:
            return None
        return SpeechRead(
            audio_base64=base64.b64encode(cached).decode("ascii"),
            processing="gemini",
        )

    async def _pace_gemini(self):
        interval = self.gemini_min_interval_seconds
        if interval <= 0:
            return
        async with self._gemini_pace_lock:
            wait = self._gemini_last_call_at + interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._gemini_last_call_at = time.monotonic()

    @staticmethod
    def _gemini_rate_limited(exc: Exception) -> bool:
        text = f"{type(exc).__name__} {exc}".upper()
        return any(
            marker in text
            for marker in ("429", "RESOURCE_EXHAUSTED", "RATE_LIMIT", "RATE LIMIT")
        )

    @staticmethod
    def _prepare_clip(raw: bytes, fallback_format: str) -> tuple[bytes, str]:
        """STT se pehle kinare ki khamoshi kaato, awaaz mat chhedo.

        Frontend clip me 20s tak leading aur 4s trailing khamoshi ja
        sakti hai — STT ki deri badhti hai. ffmpeg silenceremove se
        dono kinare trim (0.25s/0.4s saans ki jagah), 16kHz mono opus.
        Live proof: 25.0s clip 6.6s hua. Volume normalize jaan-boojh
        kar nahi hai: STT khud -60dB tak sahi sunta hai (live proof),
        aur dynaudnorm shor ko utha kar SNR 5dB clip ko GEMINI_STT_FAILED
        kar gaya tha. Bahut dheemi awaaz trim me kat jaye to asal clip
        hi jayega — awaaz is safai ki wajah se kabhi khoegi nahi.
        """
        try:
            done = subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-i", "pipe:0",
                    "-af",
                    "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.25,"
                    "areverse,"
                    "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.4,"
                    "areverse",
                    "-ar", "16000", "-ac", "1", "-c:a", "libopus", "-b:a", "48k",
                    "-f", "webm", "pipe:1",
                ],
                input=raw,
                capture_output=True,
                # Free tier ke dheeme CPU par trim atke to 15s intezaar
                # ke badle asal clip hi STT ko jaye; 8s se zyada safai
                # ka fayda deri se kam hai.
                timeout=8,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return raw, fallback_format
        out = done.stdout or b""
        # Trim ke baad khali/adhura nikle to asal clip hi sahi hai.
        if done.returncode != 0 or len(out) < 2000 or len(out) > 960000:
            return raw, fallback_format
        return out, "webm"

    async def transcribe_gemini(self, data: VoiceAudio, language="hi-Latn"):
        if not self.enabled or not self._gemini_ready():
            raise RuntimeError("GEMINI_STT_NOT_CONFIGURED")
        raw = self._decode_audio(data)
        if data.content_type == "audio/wav" and raw[8:12] != b"WAVE":
            raise ValueError("INVALID_AUDIO_CONTAINER")
        from shopping_ai.voice import AudioClip

        prepared, prepared_format = await asyncio.to_thread(
            self._prepare_clip, raw, data.content_type.removeprefix("audio/")
        )
        clip = AudioClip(format=prepared_format, data=prepared)
        provider = self._build_gemini_provider()
        await self._pace_gemini()
        started = time.monotonic()
        try:
            result = await provider.transcribe(clip, language=language)
            logger.info("voice_stt provider=gemini bytes=%s ms=%s", len(raw), round((time.monotonic()-started)*1000))
        except Exception as exc:
            code = str(getattr(exc, "code", "") or exc)
            # Sirf code aur samay log hota hai; audio/text/key kabhi nahi.
            logger.warning(
                "voice_stt_failed provider=gemini code=%s ms=%s",
                code[:80], round((time.monotonic() - started) * 1000),
            )
            if code == "GEMINI_STT_EMPTY":
                # Khamoshi/shor me koi shabd nahi mila: ye seva ki
                # nakami nahi hai. Local/Inworld raaste bhi khaali
                # transcript dete hain aur frontend use saaf
                # sambhalta hai. Pehle ye 503 banta tha, frontend
                # use server-jag raha samajh kar 6 baar dobara
                # bhejta tha — har baar quota aur Gemini call kha kar.
                return TranscriptRead(
                    text="", confidence=None, duration_seconds=None,
                    processing="gemini",
                )
            if code in {
                "GEMINI_SPEECH_AUTH_ERROR",
                "GEMINI_SPEECH_NOT_INSTALLED",
                "GEMINI_SPEECH_PROVIDER_CLOSED",
            }:
                raise RuntimeError("GEMINI_STT_NOT_CONFIGURED") from None
            if self._gemini_rate_limited(exc):
                raise RuntimeError("GEMINI_STT_RATE_LIMITED") from None
            raise
        text = str(getattr(result, "text", "") or "").strip()
        if len(text) > 2000:
            raise RuntimeError("GEMINI_TRANSCRIPT_TOO_LONG")
        # Provider ne confidence diya hi nahi (ya galat diya):
        # imaandaar null, nakli number kabhi nahi.
        confidence = self._honest_confidence(getattr(result, "confidence", None))
        return TranscriptRead(
            text=text,
            confidence=confidence,
            duration_seconds=None,
            processing="gemini",
        )

    async def synthesize_gemini(self, data: VoiceText, language="hi-Latn"):
        if not self.enabled or not self._gemini_ready():
            raise RuntimeError("GEMINI_TTS_NOT_CONFIGURED")
        spoken = self._spoken_text(data.text)
        if not spoken:
            raise ValueError("EMPTY_SPEECH")
        cached = self.cached_gemini_speech(data, language)
        if cached is not None:
            return cached
        # Provider ne abhi 429 diya tha: har turn wahi call karke
        # samay/quota na khao, turant labelled jawab do taaki
        # frontend browser ki local awaaz se bol de.
        if time.monotonic() < self._tts_rate_limited_until:
            raise RuntimeError("GEMINI_TTS_RATE_LIMITED")
        cache_key = self._tts_cache_key(spoken, language)
        provider = self._build_gemini_provider()
        await self._pace_gemini()
        started = time.monotonic()
        try:
            clip = await provider.synthesize(spoken, language=language)
            logger.info("voice_tts provider=gemini chars=%s ms=%s", len(spoken), round((time.monotonic()-started)*1000))
        except Exception as exc:
            code = str(getattr(exc, "code", "") or exc)
            logger.warning(
                "voice_tts_failed provider=gemini code=%s ms=%s",
                code[:80], round((time.monotonic() - started) * 1000),
            )
            if code in {
                "GEMINI_SPEECH_AUTH_ERROR",
                "GEMINI_SPEECH_NOT_INSTALLED",
                "GEMINI_SPEECH_PROVIDER_CLOSED",
            }:
                raise RuntimeError("GEMINI_TTS_NOT_CONFIGURED") from None
            if self._gemini_rate_limited(exc):
                self._tts_rate_limited_until = time.monotonic() + 600
                raise RuntimeError("GEMINI_TTS_RATE_LIMITED") from None
            raise
        raw = getattr(clip, "data", None)
        if (
            getattr(clip, "format", None) != "wav"
            or not isinstance(raw, (bytes, bytearray))
            or not 44 < len(raw) <= 1600000
            or raw[:4] != b"RIFF"
            or raw[8:12] != b"WAVE"
        ):
            raise RuntimeError("INVALID_GEMINI_SPEECH")
        if cache_key:
            if len(_TTS_CACHE) >= 20:
                _TTS_CACHE.pop(next(iter(_TTS_CACHE)))
            _TTS_CACHE[cache_key] = bytes(raw)
        return SpeechRead(
            audio_base64=base64.b64encode(bytes(raw)).decode("ascii"),
            processing="gemini",
        )

    @staticmethod
    def _honest_confidence(value):
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and 0 <= value <= 1
        ):
            return float(value)
        return None

    def transcribe_inworld(self, data: VoiceAudio):
        """Inworld STT (primary): POST /stt/v1/transcribe, fixed
        origin, Basic key header me, audio base64 JSON me. Sync
        formats docs me LINEAR16/MP3/OGG_OPUS/FLAC/AUTO_DETECT hain;
        webm seedha listed nahi hai, isliye sab audio AUTO_DETECT par
        bheja jata hai — webm par provider mana kare to imaandaar
        INWORLD_STT_FAILED milega, nakli transcript kabhi nahi.
        Live vyavhaar NOT VERIFIED hai (asli key se test baaki hai);
        wav/ogg pakka raasta hai."""
        if not self.enabled or not self.inworld_configured:
            raise RuntimeError("INWORLD_STT_NOT_CONFIGURED")
        raw = self._decode_audio(data)
        if data.content_type == "audio/wav" and raw[8:12] != b"WAVE":
            raise ValueError("INVALID_AUDIO_CONTAINER")

        deadline = time.monotonic() + 25
        with self._inworld_client() as client:
            result = self.inworld_json(
                client,
                "POST",
                "/stt/v1/transcribe",
                deadline=deadline,
                json={
                    "transcribeConfig": {
                        "modelId": self.inworld_stt_model,
                        "audioEncoding": "AUTO_DETECT",
                        "language": self.inworld_stt_language,
                    },
                    "audioData": {
                        "content": base64.b64encode(raw).decode("ascii")
                    },
                },
            )
        if not isinstance(result, dict) or "transcription" not in result:
            raise RuntimeError("INWORLD_STT_INVALID_RESPONSE")
        transcription = result["transcription"]
        confidence = None
        duration = None
        if isinstance(transcription, str):
            text = transcription.strip()
        elif isinstance(transcription, dict):
            raw_text = None
            for key in ("text", "transcript", "transcription"):
                if isinstance(transcription.get(key), str):
                    raw_text = transcription[key]
                    break
            if raw_text is None:
                raise RuntimeError("INWORLD_STT_INVALID_RESPONSE")
            text = raw_text.strip()
            confidence = self._honest_confidence(transcription.get("confidence"))
            for key in ("durationSeconds", "duration_seconds"):
                value = transcription.get(key)
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and math.isfinite(value)
                    and 0 <= value <= 3600
                ):
                    duration = float(value)
                    break
        else:
            raise RuntimeError("INWORLD_STT_INVALID_RESPONSE")
        if len(text) > 2000:
            raise RuntimeError("INWORLD_TRANSCRIPT_TOO_LONG")
        # Khali transcription (chuppi) imaandaar khali text hai,
        # local raaste jaisa; field hi na mile to upar error hai.
        return TranscriptRead(
            text=text,
            confidence=confidence,
            duration_seconds=duration,
            processing="inworld",
        )

    def _elevenlabs_client(self):
        import httpx

        options = {}
        if self.elevenlabs_transport is not None:
            options["transport"] = self.elevenlabs_transport
        return httpx.Client(
            timeout=20, follow_redirects=False, trust_env=False, **options
        )

    def _elevenlabs_bytes(self, client, method, path, *, deadline, **kwargs):
        # Fixed origin, no redirects/proxies/retries, key sirf
        # xi-api-key header me, jawab size seema ke andar.
        key = self.elevenlabs_api_key.strip()
        if not key or any(char.isspace() for char in key):
            raise RuntimeError("ELEVENLABS_AUTH_UNAVAILABLE")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("ELEVENLABS_TIMEOUT")
        with client.stream(
            method,
            "https://api.elevenlabs.io" + path,
            headers={"xi-api-key": key},
            timeout=min(20, remaining),
            **kwargs,
        ) as response:
            if response.status_code == 429:
                raise RuntimeError("ELEVENLABS_RATE_LIMITED")
            if response.status_code != 200:
                raise RuntimeError("ELEVENLABS_REQUEST_FAILED")
            content_type = response.headers.get("content-type", "").split(";")[0]
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                if time.monotonic() >= deadline:
                    raise RuntimeError("ELEVENLABS_TIMEOUT")
                size += len(chunk)
                if size > 1400000:
                    raise RuntimeError("ELEVENLABS_RESPONSE_TOO_LARGE")
                chunks.append(chunk)
        return content_type, b"".join(chunks)

    def transcribe_elevenlabs(self, data: VoiceAudio):
        """ElevenLabs STT dhaancha: POST /v1/speech-to-text,
        multipart file + model_id, xi-api-key header. Key aate hi
        chalega; live vyavhaar NOT VERIFIED hai."""
        if not self.enabled or not self.elevenlabs_configured:
            raise RuntimeError("ELEVENLABS_STT_NOT_CONFIGURED")
        raw = self._decode_audio(data)
        if data.content_type == "audio/wav" and raw[8:12] != b"WAVE":
            raise ValueError("INVALID_AUDIO_CONTAINER")
        extension = data.content_type.removeprefix("audio/")
        deadline = time.monotonic() + 25
        with self._elevenlabs_client() as client:
            content_type, body = self._elevenlabs_bytes(
                client,
                "POST",
                "/v1/speech-to-text",
                deadline=deadline,
                data={"model_id": self.elevenlabs_stt_model},
                files={
                    "file": (f"audio.{extension}", raw, data.content_type)
                },
            )
        if content_type != "application/json":
            raise RuntimeError("ELEVENLABS_STT_INVALID_RESPONSE")
        try:
            result = json.loads(body)
        except ValueError:
            raise RuntimeError("ELEVENLABS_STT_INVALID_RESPONSE") from None
        if not isinstance(result, dict) or not isinstance(
            result.get("text"), str
        ):
            raise RuntimeError("ELEVENLABS_STT_INVALID_RESPONSE")
        text = result["text"].strip()
        if len(text) > 2000:
            raise RuntimeError("ELEVENLABS_TRANSCRIPT_TOO_LONG")
        return TranscriptRead(
            text=text,
            # language_probability transcript confidence nahi hai;
            # asal confidence mile to hi, warna imaandaar null.
            confidence=self._honest_confidence(result.get("confidence")),
            duration_seconds=None,
            processing="elevenlabs",
        )

    def synthesize_elevenlabs(self, data: VoiceText):
        """ElevenLabs TTS dhaancha: POST /v1/text-to-speech/{voice},
        xi-api-key header, JSON text/model_id. Jawab pcm_16000 manga
        jata hai aur use saaf WAV header me lapeta jata hai, taaki
        frontend ko hamesha asal WAV mile; mp3 aaye to imaandaar
        error, nakli WAV kabhi nahi. Live NOT VERIFIED hai."""
        voice_id = self.elevenlabs_voice_id.strip()
        if (
            not self.enabled
            or not self.elevenlabs_configured
            or not voice_id
            or not re.fullmatch(r"[A-Za-z0-9_-]+", voice_id)
        ):
            raise RuntimeError("ELEVENLABS_TTS_NOT_CONFIGURED")
        if not data.text.strip():
            raise ValueError("EMPTY_SPEECH")
        deadline = time.monotonic() + 25
        with self._elevenlabs_client() as client:
            content_type, raw = self._elevenlabs_bytes(
                client,
                "POST",
                f"/v1/text-to-speech/{voice_id}",
                deadline=deadline,
                params={"output_format": "pcm_16000"},
                json={
                    "text": data.text,
                    "model_id": self.elevenlabs_tts_model,
                },
            )
        if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
            wav = raw
        elif content_type in {
            "audio/pcm",
            "audio/x-pcm",
            "application/octet-stream",
            "",
        } and len(raw) % 2 == 0:
            import wave

            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(16000)
                output.writeframes(raw)
            wav = buffer.getvalue()
        else:
            raise RuntimeError("INVALID_ELEVENLABS_SPEECH")
        if not 44 < len(wav) <= 1000000:
            raise RuntimeError("INVALID_ELEVENLABS_SPEECH")
        return SpeechRead(
            audio_base64=base64.b64encode(wav).decode("ascii"),
            processing="elevenlabs",
        )

    def transcribe(self, data: VoiceAudio):
        if not self.status().transcription_ready:
            raise RuntimeError("LOCAL_TRANSCRIPTION_UNAVAILABLE")
        raw = self._decode_audio(data)
        import av
        import numpy as np
        from faster_whisper import WhisperModel

        chunks, samples = [], 0
        with av.open(io.BytesIO(raw), mode="r") as container:
            if len(container.streams.audio) != 1:
                raise ValueError("ONE_AUDIO_STREAM_REQUIRED")
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
            for frame in container.decode(audio=0):
                for converted in resampler.resample(frame):
                    samples += converted.samples
                    if samples > 1920000:
                        raise ValueError("AUDIO_TOO_LONG")
                    chunks.append(converted.to_ndarray().reshape(-1))
        if samples < 4000:
            raise ValueError("AUDIO_TOO_SHORT")
        audio = np.concatenate(chunks)
        duration = samples / 16000
        frame_size = 320  # 20 ms; whole-clip RMS loses quiet words after silence.
        frames = audio[:len(audio) // frame_size * frame_size].reshape(-1, frame_size)
        levels = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
        voiced = np.flatnonzero(levels >= 0.003)
        if len(voiced) < 3:
            return TranscriptRead(text="", confidence=0, duration_seconds=duration)
        # Preserve the beginning/end of speech, while avoiding language detection
        # over an entire idle recording. Duration limits above still use raw audio.
        first = max(0, int(voiced[0]) * frame_size - 4000)
        last = min(len(audio), (int(voiced[-1]) + 1) * frame_size + 8000)
        audio = audio[first:last]
        with self.model_lock:
            if self.model is None:
                self.model = WhisperModel(
                    self.model_path,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=max(1, min(4, os.cpu_count() or 2)),
                    num_workers=1,
                    local_files_only=True,
                )
            options = {
                "beam_size": 3,
                "temperature": 0,
                "condition_on_previous_text": False,
                "vad_filter": True,
                "vad_parameters": {"min_silence_duration_ms": 450},
            }
            segments, info = self.model.transcribe(audio, **options)
            # Short Hindi/Hinglish clips can be identified as Urdu. The supported
            # Hindi dialogue needs its original script, never an English translation
            # (which can change amounts/quantities). Bound recovery to one local pass.
            if getattr(info, "language", None) == "ur":
                segments, _ = self.model.transcribe(audio, language="hi", **options)
            accepted = [
                part
                for part in segments
                if part.no_speech_prob < 0.6
                and part.avg_logprob > -1
                and getattr(part, "compression_ratio", 0) <= 2.4
            ]
        text = " ".join(part.text.strip() for part in accepted).strip()
        if len(text) > 2000:
            raise ValueError("TRANSCRIPT_TOO_LONG")
        tokens = text.casefold().split()
        # Repetitive ASR hallucinations can carry a high log probability. Do not
        # send a noise-generated stream of repeated amounts into conversation.
        if len(tokens) > 12 and max(tokens.count(token) for token in set(tokens)) > len(tokens) / 2:
            return TranscriptRead(text="", confidence=0, duration_seconds=duration)
        confidence = min((math.exp(part.avg_logprob) for part in accepted), default=0)
        return TranscriptRead(
            text=text, confidence=min(1, confidence), duration_seconds=duration
        )

    def synthesize(self, data: VoiceText):
        if not self.status().playback_ready:
            raise RuntimeError("LOCAL_PLAYBACK_UNAVAILABLE")
        if self.output_provider == "inworld":
            return self.synthesize_inworld(data)
        encoded = base64.b64encode(WINDOWS_WAV.encode("utf-16-le")).decode("ascii")
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                encoded,
            ],
            input=json.dumps({"text": data.text}, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            timeout=30,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = base64.b64decode(result.stdout.strip(), validate=True)
        if not 44 < len(raw) <= 700000 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
            raise RuntimeError("INVALID_LOCAL_SPEECH")
        return SpeechRead(audio_base64=base64.b64encode(raw).decode("ascii"))

    def _inworld_client(self):
        import httpx

        # Fake transport sirf tests me aata hai; asal raaste me
        # transport pass hi nahi hota (fixed origin inworld_json me).
        options = {}
        if self.inworld_transport is not None:
            options["transport"] = self.inworld_transport
        return httpx.Client(
            timeout=20, follow_redirects=False, trust_env=False, **options
        )

    def inworld_json(self, client, method, path, *, deadline, **kwargs):
        # Fixed origin, no redirects, proxies, retries, user-controlled URL or logs.
        if not self.api_key.strip() or any(char.isspace() for char in self.api_key):
            raise RuntimeError("INWORLD_AUTH_UNAVAILABLE")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("INWORLD_TIMEOUT")
        with client.stream(
            method,
            "https://api.inworld.ai" + path,
            headers={
                "Authorization": "Basic " + self.api_key,
                "Accept": "application/json",
            },
            timeout=min(20, remaining),
            **kwargs,
        ) as response:
            if response.status_code == 429:
                raise RuntimeError("INWORLD_RATE_LIMITED")
            if (
                response.status_code != 200
                or response.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                raise RuntimeError("INWORLD_REQUEST_FAILED")
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                if time.monotonic() >= deadline:
                    raise RuntimeError("INWORLD_TIMEOUT")
                size += len(chunk)
                if size > 1400000:
                    raise RuntimeError("INWORLD_RESPONSE_TOO_LARGE")
                chunks.append(chunk)
        return json.loads(b"".join(chunks))

    def synthesize_inworld(self, data: VoiceText):
        # Inworld interprets square brackets/markup as performance instructions.
        # Only our constant direction may control delivery; product/user text is
        # spoken as plain data. Do not translate identifiers, sizes or prices.
        spoken = re.sub(r"<[^>]{0,220}>", " ", data.text)
        spoken = " ".join(spoken.replace("[", " ").replace("]", " ").split())
        if not spoken:
            raise ValueError("EMPTY_SPEECH")
        hindi = bool(re.search(r"[\u0900-\u097f]|\b(?:namaste|aap|aapki|bataiye|batao|chahiye|boliye|karun|karo|hoon|hain|nahi|mein|kaunsa|kaise)\b", spoken, re.I))
        language = "Hindi" if hindi else "English"
        direction = (
            f"[Speak clearly in {language}, warmly and conversationally. "
            "Articulate names and numbers carefully.] "
        ) if self.model_id == "inworld-tts-2" else ""
        deadline = time.monotonic() + 25
        with self._inworld_client() as client:
            if not self.voice_verified:
                matches, token = set(), ""
                for _ in range(10):
                    page = self.inworld_json(
                        client,
                        "GET",
                        "/voices/v1/voices",
                        deadline=deadline,
                        params={"pageSize": 100, "pageToken": token},
                    )
                    for voice in page.get("voices", []):
                        if (
                            str(voice.get("displayName", "")).casefold()
                            == self.voice_name.casefold()
                        ):
                            identifier = voice.get("voiceId")
                            if (
                                isinstance(identifier, str)
                                and 0 < len(identifier) <= 200
                            ):
                                matches.add(identifier)
                    token = page.get("nextPageToken", "")
                    if not token:
                        break
                if token or len(matches) != 1:
                    raise RuntimeError("INWORLD_VOICE_NOT_UNIQUE_OR_UNAVAILABLE")
                resolved = matches.pop()
                if self.voice_id and self.voice_id != resolved:
                    raise RuntimeError("INWORLD_VOICE_ID_NAME_MISMATCH")
                # A configured ID must still match the voice advertised to the user.
                self.voice_id = resolved
                self.voice_verified = True
            result = self.inworld_json(
                client,
                "POST",
                "/tts/v1/voice",
                deadline=deadline,
                json={
                    "text": direction + spoken,
                    "voiceId": self.voice_id,
                    "modelId": self.model_id,
                    **({"language": "hi-IN"} if hindi else {}),
                    **({"deliveryMode": "STABLE"} if self.model_id == "inworld-tts-2" else {}),
                    "enhanceGeneration": True,
                    "audioConfig": {
                        "audioEncoding": "LINEAR16",
                        "sampleRateHertz": 24000,
                        "speakingRate": 0.95,
                    },
                },
            )
        raw = base64.b64decode(result["audioContent"], validate=True)
        if not 44 < len(raw) <= 1000000 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
            raise RuntimeError("INVALID_INWORLD_SPEECH")
        return SpeechRead(
            audio_base64=base64.b64encode(raw).decode("ascii"), processing="inworld"
        )


@lru_cache(maxsize=4)
def local_voice(
    enabled: bool,
    model_path: str,
    output_provider="windows",
    api_key="",
    voice_id="",
    voice_name="Aarav",
    model_id="inworld-tts-2",
    stt_provider="local",
    gemini_api_key="",
    gemini_stt_model="gemini-3.5-flash-lite",
    gemini_tts_model="gemini-3.8-flash-lite-tts",
    gemini_tts_voice="Kore",
    gemini_min_interval_seconds=0.0,
    gemini_timeout_seconds=30.0,
    inworld_stt_model="inworld/inworld-stt-1.5",
    inworld_stt_language="hi-IN",
    elevenlabs_api_key="",
    elevenlabs_voice_id="",
    elevenlabs_stt_model="scribe_v1",
    elevenlabs_tts_model="eleven_multilingual_v2",
):
    return LocalVoice(
        enabled,
        model_path,
        output_provider,
        api_key,
        voice_id,
        voice_name,
        model_id,
        stt_provider=stt_provider,
        gemini_api_key=gemini_api_key,
        gemini_stt_model=gemini_stt_model,
        gemini_tts_model=gemini_tts_model,
        gemini_tts_voice=gemini_tts_voice,
        gemini_min_interval_seconds=gemini_min_interval_seconds,
        gemini_timeout_seconds=gemini_timeout_seconds,
        inworld_stt_model=inworld_stt_model,
        inworld_stt_language=inworld_stt_language,
        elevenlabs_api_key=elevenlabs_api_key,
        elevenlabs_voice_id=elevenlabs_voice_id,
        elevenlabs_stt_model=elevenlabs_stt_model,
        elevenlabs_tts_model=elevenlabs_tts_model,
    )


_ENGINE_CACHE: dict[tuple, LocalVoice] = {}


def engine_from_settings(config):
    """Router aur /health dono ek hi tareeke se config pass karein,
    taaki status aur health kabhi alag kahani na sunayein. Key sirf
    engine ke andar jati hai, bahar kabhi nahi."""
    # Key ka hash (key khud nahi): key badle to purana engine purani
    # key ke saath chipka na rahe. Baaki har config jo engine ko
    # badalta hai, cache key me hai — pehle model path/voice/model
    # badalne par bhi purana engine hi milta tha.
    def key_fingerprint(value):
        raw = value.get_secret_value() if hasattr(value, "get_secret_value") else value
        return hashlib.sha256((raw or "").encode()).hexdigest()[:16]

    cache_key = (
        config.AI_LOCAL_VOICE_ENABLED, config.AI_LOCAL_STT_MODEL_PATH,
        config.AI_STT_PROVIDER, config.AI_VOICE_OUTPUT_PROVIDER,
        config.GEMINI_STT_MODEL, config.GEMINI_TTS_MODEL,
        config.GEMINI_TTS_VOICE, config.GEMINI_SPEECH_MIN_INTERVAL_SECONDS,
        config.GEMINI_SPEECH_TIMEOUT_SECONDS,
        key_fingerprint(config.GEMINI_API_KEY),
        key_fingerprint(config.INWORLD_API_KEY),
        config.INWORLD_VOICE_ID, config.INWORLD_VOICE_NAME,
        config.INWORLD_MODEL_ID, config.INWORLD_STT_MODEL,
        config.INWORLD_STT_LANGUAGE,
        key_fingerprint(config.ELEVENLABS_API_KEY),
        config.ELEVENLABS_VOICE_ID, config.ELEVENLABS_STT_MODEL,
        config.ELEVENLABS_TTS_MODEL,
    )
    cached = _ENGINE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    engine = local_voice(
        config.AI_LOCAL_VOICE_ENABLED,
        config.AI_LOCAL_STT_MODEL_PATH,
        config.AI_VOICE_OUTPUT_PROVIDER,
        config.INWORLD_API_KEY.get_secret_value() if config.INWORLD_API_KEY else "",
        config.INWORLD_VOICE_ID,
        config.INWORLD_VOICE_NAME,
        config.INWORLD_MODEL_ID,
        stt_provider=config.AI_STT_PROVIDER,
        gemini_api_key=config.GEMINI_API_KEY or "",
        gemini_stt_model=config.GEMINI_STT_MODEL,
        gemini_tts_model=config.GEMINI_TTS_MODEL,
        gemini_tts_voice=config.GEMINI_TTS_VOICE,
        gemini_min_interval_seconds=config.GEMINI_SPEECH_MIN_INTERVAL_SECONDS,
        gemini_timeout_seconds=config.GEMINI_SPEECH_TIMEOUT_SECONDS,
        inworld_stt_model=config.INWORLD_STT_MODEL,
        inworld_stt_language=config.INWORLD_STT_LANGUAGE,
        elevenlabs_api_key=(
            config.ELEVENLABS_API_KEY.get_secret_value()
            if config.ELEVENLABS_API_KEY
            else ""
        ),
        elevenlabs_voice_id=config.ELEVENLABS_VOICE_ID,
        elevenlabs_stt_model=config.ELEVENLABS_STT_MODEL,
        elevenlabs_tts_model=config.ELEVENLABS_TTS_MODEL,
    )
    _ENGINE_CACHE.clear()
    _ENGINE_CACHE[cache_key] = engine
    return engine
