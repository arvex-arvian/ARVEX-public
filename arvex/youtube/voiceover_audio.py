"""Reading, decoding and timing the voiceover audio of a Short (#843), split out of `voiceover.py` (#1767).
`from arvex.youtube.voiceover import X` still works for every name here."""

from __future__ import annotations

import io
import logging
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from .ffmpeg import FfmpegError, Runner
from .words import Word

log = logging.getLogger("arvex.youtube.voiceover")  # the same logger name as before the split

VOICE_WAV = "voice.wav"
RAW_WAV = ".voice.raw.wav"
RATE = 48000
TIMER_RATE = 16000
DECODE_TIMEOUT = 30.0


class WordTimer(Protocol):
    async def word_times(self, audio: np.ndarray) -> list[tuple[str, float, float]]: ...


class VoiceoverFailed(Exception):
    """No voiceover was saved. The message is short and safe to speak or log (never the script text)."""


@dataclass
class _Clip:
    text: str
    audio: bytes
    boundaries: list[tuple[str, float, float]] | None = None  # Edge word boundaries, when Edge spoke
    samples: np.ndarray | None = None  # already decoded (the one take), so it isn't decoded twice


def _read_wav(data: bytes) -> tuple[np.ndarray, int]:
    """16-bit mono WAV as float32 samples and its rate. ValueError for anything else."""
    try:
        with wave.open(io.BytesIO(data)) as clip:
            if clip.getnchannels() != 1 or clip.getsampwidth() != 2:
                raise ValueError("not 16-bit mono")
            rate = clip.getframerate()
            frames = clip.readframes(clip.getnframes())
    except (wave.Error, EOFError) as exc:
        raise ValueError("not a WAV file") from exc
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0, rate


def _resample(samples: np.ndarray, rate: int, to: int) -> np.ndarray:
    if rate == to or samples.size == 0:
        return samples
    n = max(1, round(samples.size * to / rate))
    return np.interp(np.linspace(0, samples.size - 1, n), np.arange(samples.size), samples).astype(np.float32)


def _wav_bytes(samples: np.ndarray, rate: int) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm.tobytes())
    return buf.getvalue()


async def _decode(clip: _Clip, n: int, tmp: Path, runner: Runner, warn: bool = True) -> np.ndarray:
    """The clip as float32 samples at RATE. A WAV is read here; anything else (Edge's MP3) needs ffmpeg.
    `warn=False` leaves the warning to the caller (the one take logs one warning of its own)."""
    try:
        samples, rate = _read_wav(clip.audio)
        return _resample(samples, rate, RATE)
    except ValueError:
        pass
    src, out = tmp / f"line-{n}.audio", tmp / f"line-{n}.wav"
    src.write_bytes(clip.audio)
    try:
        await runner(["-i", str(src), "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(out)], DECODE_TIMEOUT)
        samples, rate = _read_wav(out.read_bytes())
    except (FfmpegError, OSError, ValueError) as exc:
        if warn:
            log.warning("Short voiceover: line %d couldn't be decoded (%s)", n, type(exc).__name__)
        raise VoiceoverFailed("the voice audio couldn't be read (is ffmpeg installed?)") from None
    if rate != RATE:
        raise VoiceoverFailed("the decoded voice has the wrong format")
    return samples


async def _time_line(clip: _Clip, samples: np.ndarray, timer: WordTimer | None) -> tuple[list[Word], str]:
    """The line's timed words relative to its start, and where they came from."""
    if clip.boundaries:
        return [Word(*b) for b in clip.boundaries], "edge"
    if timer is not None:
        try:
            timed = await timer.word_times(_resample(samples, RATE, TIMER_RATE))
        except Exception as exc:
            log.warning("Short voiceover: word timing failed (%s); estimating", type(exc).__name__)
            timed = []
        if timed:
            return [Word(*t) for t in timed], "whisper"
    return [], "estimate"
