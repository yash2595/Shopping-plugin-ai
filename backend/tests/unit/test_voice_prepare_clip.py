"""STT se pehle clip safai: khamoshi trim, dheemi awaaz upar.

Live proof (2026-12-30): 15s leading + 4s trailing khamoshi wala
25.0s clip 6.6s hua; -60dB awaaz trim-first order me kat gayi thi
(461 byte), isliye normalize pehle, trim baad me hai.
"""

import io
import math
import shutil
import struct
import wave

import pytest

from app.services.local_voice import LocalVoice

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg nahi hai, raw clip fallback hai"
)


def _wav(seconds: float, amplitude: float, silence_before: float = 0.0) -> bytes:
    rate = 16000
    frames = []
    for _ in range(int(rate * silence_before)):
        frames.append(0)
    for i in range(int(rate * seconds)):
        frames.append(int(amplitude * 32767 * math.sin(2 * math.pi * 220 * i / rate)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(struct.pack(f"<{len(frames)}h", *frames))
    return buffer.getvalue()


def test_leading_silence_is_trimmed() -> None:
    raw = _wav(2.0, 0.3, silence_before=10.0)
    out, fmt = LocalVoice._prepare_clip(raw, "wav")
    assert fmt == "webm"
    # 12s ka raw clip trim ke baad bolne wale hisse ke aas-paas rehna
    # chahiye — opus 48kbps par 3s se kam matlab 20KB se neeche.
    assert len(out) < 20000


def test_very_quiet_speech_is_not_lost() -> None:
    # -60dB ke aas-paas ki awaaz trim me kat sakti hai; tab asal clip
    # hi aage jana chahiye, khali clip kabhi nahi.
    raw = _wav(2.0, 0.001)
    out, fmt = LocalVoice._prepare_clip(raw, "wav")
    assert len(out) > 2000
    assert fmt in ("webm", "wav")


def test_garbage_audio_falls_back_to_raw() -> None:
    raw = b"not audio at all" * 10
    out, fmt = LocalVoice._prepare_clip(raw, "webm")
    assert out == raw
    assert fmt == "webm"
