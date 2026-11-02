"""Bounded local Whisper input and explicitly selected Windows/Inworld speech.

No recording, model downloads, shell interpolation or audio persistence.
Only the Inworld output provider sends reply text to its fixed HTTPS endpoint.
"""

import asyncio
import base64
import io
import json
import math
import os
import re
import subprocess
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
    processing: Literal["local", "hybrid"] = "local"
    output_provider: Literal["windows", "inworld"] = "windows"
    voice_name: str = "Windows installed voice"


class VoiceAudio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio_base64: str = Field(min_length=1, max_length=240000)
    content_type: Literal["audio/webm", "audio/wav", "audio/ogg"]


class VoiceText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=220)


class TranscriptRead(BaseModel):
    text: str
    confidence: float
    duration_seconds: float
    processing: Literal["local"] = "local"


class SpeechRead(BaseModel):
    audio_base64: str
    content_type: Literal["audio/wav"] = "audio/wav"
    processing: Literal["local", "inworld"] = "local"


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
    ):
        self.enabled, self.model_path = enabled, model_path
        self.output_provider, self.api_key = output_provider, api_key
        self.voice_id, self.voice_name, self.model_id = voice_id, voice_name, model_id
        self.voice_verified = False
        self.model = None
        self.model_lock = threading.Lock()
        self.capacity = asyncio.Semaphore(1)

    def status(self):
        return VoiceStatus(
            enabled=self.enabled,
            transcription_ready=self.enabled
            and bool(self.model_path)
            and (Path(self.model_path) / "model.bin").is_file(),
            playback_ready=self.enabled
            and (
                bool(self.api_key.strip())
                if self.output_provider == "inworld"
                else os.name == "nt"
            ),
            processing="hybrid" if self.output_provider == "inworld" else "local",
            output_provider=self.output_provider,
            voice_name=self.voice_name
            if self.output_provider == "inworld"
            else "Windows installed voice",
        )

    async def run(self, function, *args):
        await asyncio.wait_for(self.capacity.acquire(), timeout=0.5)
        task = asyncio.create_task(asyncio.to_thread(function, *args))

        def release(done):
            self.capacity.release()
            if not done.cancelled():
                done.exception()  # Consume late exceptions after a disconnected client.

        task.add_done_callback(release)
        return await asyncio.wait_for(asyncio.shield(task), timeout=60)

    def transcribe(self, data: VoiceAudio):
        if not self.status().transcription_ready:
            raise RuntimeError("LOCAL_TRANSCRIPTION_UNAVAILABLE")
        raw = base64.b64decode(data.audio_base64, validate=True)
        if not 44 <= len(raw) <= 180000:
            raise ValueError("INVALID_AUDIO_SIZE")
        signatures = {
            "audio/webm": b"\x1aE\xdf\xa3",
            "audio/wav": b"RIFF",
            "audio/ogg": b"OggS",
        }
        if not raw.startswith(signatures[data.content_type]):
            raise ValueError("INVALID_AUDIO_CONTAINER")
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
                    if samples > 320000:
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
        import httpx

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
        with httpx.Client(
            timeout=20, follow_redirects=False, trust_env=False
        ) as client:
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


@lru_cache(maxsize=2)
def local_voice(
    enabled: bool,
    model_path: str,
    output_provider="windows",
    api_key="",
    voice_id="",
    voice_name="Aarav",
    model_id="inworld-tts-2",
):
    return LocalVoice(
        enabled, model_path, output_provider, api_key, voice_id, voice_name, model_id
    )
