"""What every voice shares: the `Synthesizer` shape, WAV helpers and clip lengths. Moved out of `tts.py` (#1730)."""

from __future__ import annotations

import io
import wave
from typing import Protocol


class Synthesizer(Protocol):
    async def synthesize(self, text: str) -> bytes: ...


def _short(exc: Exception) -> str:
    """One line about an error, for a log that shouldn't look like a crash."""
    text = " ".join(str(exc).split())[:120]
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def to_wav(samples, sample_rate: int) -> bytes:
    """16-bit mono WAV from float samples in -1..1."""
    import numpy as np

    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()


def is_wav(audio: bytes) -> bool:
    return audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"


def estimate_mp3_seconds(audio: bytes) -> float:
    """Rough duration of Edge TTS output (24 kHz, 48 kbit/s mono MP3)."""
    return len(audio) / 6000.0


def estimate_audio_seconds(audio: bytes) -> float:
    """Duration of a clip from either voice."""
    if is_wav(audio):
        try:
            with wave.open(io.BytesIO(audio)) as clip:
                return clip.getnframes() / clip.getframerate()
        except (wave.Error, EOFError, ZeroDivisionError):
            pass
    return estimate_mp3_seconds(audio)
