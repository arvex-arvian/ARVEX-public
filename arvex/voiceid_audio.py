"""Voice ID's constants, errors and audio checks: reading a WAV, how much speech it holds, clip quality.

Moved from voiceid.py (#1729). Nothing here is logged, written or sent anywhere: it only reads audio.
"""

from __future__ import annotations

import contextlib
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

import numpy as np

PROFILE = "dilshan"
SAMPLE_RATE = 16000
MIN_SECONDS = 3.0  # of speech; a shorter clip is too thin for a voiceprint (design note: under ~1 s never matches)
SILENCE_RMS = 0.005  # on a -1..1 scale; 20 ms frames quieter than this count as silence
EMBEDDING_FILE = "embedding.npy"
RECORDING_FILE = "enrolment.wav"
_PROFILE_NAME = re.compile(r"^[a-z0-9_-]+$")
FRAME_SECONDS = 0.02  # the quality checks judge 20 ms frames
MAX_UPLOAD_SECONDS = 180.0  # a dropped recording is cut to this much
NEEDS_PACKAGES = ("Voice ID needs extra packages: torch and speechbrain. "
                  "Install them with  pip install torch speechbrain  and try again.")
LOCK_MIN_SECONDS = 1.0  # voice lock: less speech than this can't be checked (design note: never matches)
LOCK_THRESHOLD = 0.55  # voice lock: cosine score at or above this is a match; ARVEX_VOICE_LOCK_THRESHOLD
LOCK_WAIT_SECONDS = 1.0  # the gate waits this long for a verdict, then the turn counts as unknown
MODEL_FILE = "hyperparams.yaml"  # present once the model was downloaded into the model folder


class VoiceIdError(Exception):
    """Something the user can fix. The message is safe to print as is."""


class SpeakerVerifier(Protocol):
    def embed(self, audio: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray: ...


@dataclass(frozen=True)
class EnrolResult:
    replaced: bool
    seconds: float


@dataclass(frozen=True)
class QualityConfig:
    """What a good enrolment clip looks like and what the "Hello ARVEX" score means. Placeholders until measured."""

    min_speech_rms: float = 0.02  # ARVEX_ENROL_MIN_SPEECH_RMS: quieter speech is "too quiet"
    min_snr_db: float = 15.0  # ARVEX_ENROL_MIN_SNR_DB: speech this far over the noise floor, or "too much noise"
    min_clip_seconds: float = 1.5  # ARVEX_ENROL_MIN_CLIP_SECONDS of speech in one clip
    strong: float = 0.55  # ARVEX_VOICE_STRONG: a cosine score at or over this is Strong
    ok: float = 0.40  # ARVEX_VOICE_OK: at or over this (and under strong) is OK; under it is Weak


def _profile_dir(voice_dir: Path, profile: str) -> Path:
    if not _PROFILE_NAME.match(profile):
        raise VoiceIdError("That profile name isn't allowed. Use lowercase letters, digits, - or _.")
    return Path(voice_dir) / profile


def _resample(audio: np.ndarray, sr: int, target: int = SAMPLE_RATE) -> np.ndarray:
    if sr == target or audio.size == 0:
        return audio
    n = max(1, round(audio.size * target / sr))
    return np.interp(np.linspace(0, audio.size - 1, n), np.arange(audio.size), audio).astype(np.float32)


def load_wav(source: Path | BinaryIO, max_seconds: float | None = None) -> tuple[np.ndarray, int]:
    """Read a PCM16 WAV (mono or stereo) as float32 in -1..1, mono. Returns (samples, sample rate).

    `source` is a path or an open binary file (an upload is read from memory, never from a path the browser chose).
    `max_seconds` reads no more than that much, so a very long recording costs little.
    """
    try:
        with contextlib.closing(wave.open(source if hasattr(source, "read") else str(source), "rb")) as wav:
            channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
            frames = wav.getnframes()
            if max_seconds is not None and rate > 0:
                frames = min(frames, int(max_seconds * rate))
            raw = wav.readframes(frames)
    except (OSError, EOFError, wave.Error) as exc:
        raise VoiceIdError("I couldn't read that file as a WAV recording. "
                           "Check the path and that it is a .wav file.") from exc
    if width != 2 or channels not in (1, 2) or rate <= 0:
        raise VoiceIdError("That WAV isn't 16-bit PCM mono or stereo. Save it as a 16-bit WAV and try again.")
    raw = raw[: len(raw) - len(raw) % (2 * channels)]
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1)
    return samples, rate


def audio_from_wav(source: Path | BinaryIO, max_seconds: float = MAX_UPLOAD_SECONDS) -> np.ndarray:
    """A WAV as 16 kHz mono float32, at most `max_seconds` long. Raises VoiceIdError with a plain message."""
    audio, sr = load_wav(source, max_seconds)
    return _resample(audio, sr)


def _frame_rms(audio: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    frame = max(1, int(sr * FRAME_SECONDS))
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    usable = audio[: audio.size - audio.size % frame].reshape(-1, frame)
    if usable.size == 0:
        return np.zeros(0, dtype=np.float32)
    return np.sqrt((usable ** 2).mean(axis=1))


def _speech_seconds(audio: np.ndarray, sr: int) -> float:
    """Seconds of audio that are not silent, judged in 20 ms frames."""
    return float((_frame_rms(audio, sr) >= SILENCE_RMS).sum() * max(1, int(sr * FRAME_SECONDS)) / sr)


def speech_seconds(audio: np.ndarray) -> float:
    """Seconds of speech in 16 kHz audio (for "was that long enough" without the other checks)."""
    return _speech_seconds(audio, SAMPLE_RATE)


def estimate_noise_floor(audio: np.ndarray) -> float:
    """The background level of a recording that has no separate room reading: its quietest tenth of frames."""
    rms = _frame_rms(audio)
    return float(np.percentile(rms, 10)) if rms.size else 0.0


def check_clip(audio: np.ndarray, noise_floor: float, cfg: QualityConfig, min_seconds: float | None = None) -> str:
    """"great", "too_quiet", "too_noisy" or "too_short" for 16 kHz audio. The first failure in that order wins.

    A frame is speech when it is over max(SILENCE_RMS, 2 * noise_floor); `noise_floor` is the room's level.
    Pure and fast: it only reads `audio`.
    """
    rms = _frame_rms(audio)
    speech = rms[rms >= max(SILENCE_RMS, 2.0 * noise_floor)]
    level = float(np.sqrt((speech ** 2).mean())) if speech.size else 0.0
    if level < cfg.min_speech_rms:
        return "too_quiet"
    if 20.0 * np.log10(level / max(noise_floor, 1e-6)) < cfg.min_snr_db:
        return "too_noisy"
    if speech.size * FRAME_SECONDS < (cfg.min_clip_seconds if min_seconds is None else min_seconds):
        return "too_short"
    return "great"


def strength(score: float, cfg: QualityConfig) -> str:
    """"strong", "ok" or "weak" for a cosine score against the voiceprint."""
    if score >= cfg.strong:
        return "strong"
    return "ok" if score >= cfg.ok else "weak"
