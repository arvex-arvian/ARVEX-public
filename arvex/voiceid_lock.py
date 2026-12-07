"""Voice lock (#130): who is speaking, per turn, scored on this PC. Moved from voiceid.py (#1729).

Holds a score per turn, never the audio or the embedding, and logs only an exception's type.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np

from .voiceid_audio import (
    EMBEDDING_FILE,
    LOCK_MIN_SECONDS,
    LOCK_THRESHOLD,
    LOCK_WAIT_SECONDS,
    PROFILE,
    SAMPLE_RATE,
    SpeakerVerifier,
    VoiceIdError,
    _profile_dir,
    _speech_seconds,
)

log = logging.getLogger("arvex.voiceid")  # one logger name for voice ID, as before

# --- voice lock: who is speaking, per turn (#130) ----------------------------------------------------------
SpeakerVerdict = Literal["match", "no_match", "unknown"]
# How a turn started: the wake word, the hotkey or a click, typed on this PC, text from the phone, or ARVEX itself.
Trigger = Literal["wake", "hotkey", "typed", "remote", "internal"]


@dataclass(frozen=True)
class SpeakerResult:
    """Who spoke this turn. Holds a score but never the audio or the embedding."""

    verdict: SpeakerVerdict
    trigger: str
    score: float | None  # cosine; None when unknown
    reason: str  # ok, no_voiceprint, too_short, not_installed, error, timeout or no_audio
    speaker: str | None = None  # on a no_match: the other enrolled person it matched, if any (#254)
    role: str | None = None  # that person's level from arvex.voiceroles: family or guest


def _unknown(trigger: str, reason: str) -> SpeakerResult:
    return SpeakerResult("unknown", trigger, None, reason)


class SpeakerCheck:
    """A verdict that is being worked out. Await result() only when something needs it; it never raises."""

    def __init__(self, trigger: str, task: asyncio.Future | None = None, ready: SpeakerResult | None = None) -> None:
        self.trigger = trigger
        self._task = task
        self._ready = ready

    @classmethod
    def done(cls, result: SpeakerResult) -> SpeakerCheck:
        return cls(result.trigger, ready=result)

    async def result(self, timeout: float = LOCK_WAIT_SECONDS) -> SpeakerResult:
        if self._ready is not None:
            return self._ready
        try:
            return await asyncio.wait_for(asyncio.shield(self._task), timeout)
        except asyncio.TimeoutError:
            return _unknown(self.trigger, "timeout")
        except asyncio.CancelledError:
            if self._task is not None and self._task.cancelled():
                return _unknown(self.trigger, "error")
            raise
        except Exception:
            return _unknown(self.trigger, "error")


def role_of(voice_dir: Path, name: str | None) -> str | None:
    """arvex.voiceroles.role_of, imported late: voiceroles imports guest, which imports this module."""
    from .voiceroles import role_of as _role_of

    return _role_of(voice_dir, name)


NOT_PEOPLE = ("arvex", "model")  # ARVEX's own voiceprint and the model cache sit next to the profiles
ROLE_FILE = "role.txt"  # a family member's level (arvex.voiceroles), removed with their voiceprint


class VoiceLockVerifier:
    """Scores each turn's audio against the saved voiceprint, on one worker thread (never two at once)."""

    def __init__(self, voice_dir: Path, verifier: SpeakerVerifier, threshold: float = LOCK_THRESHOLD,
                 min_seconds: float = LOCK_MIN_SECONDS, profile: str = PROFILE) -> None:
        self.voice_dir = Path(voice_dir)
        self.verifier = verifier
        self.threshold = threshold
        self.min_seconds = min_seconds
        self.profile = profile
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="arvex-voicelock")
        self._lock = threading.Lock()
        self._print: tuple[int, np.ndarray] | None = None  # (mtime of the file, unit vector)
        self.warming: asyncio.Future | None = None

    def start(self, audio: np.ndarray | None, trigger: str) -> SpeakerCheck:
        """Begin scoring `audio` now. Needs a running event loop."""
        if audio is None or getattr(audio, "size", 0) == 0:
            return SpeakerCheck.done(_unknown(trigger, "no_audio"))
        future = asyncio.get_running_loop().run_in_executor(self._pool, self._score, audio, trigger)
        return SpeakerCheck(trigger, future)

    async def warm_up(self) -> None:
        """Load the voiceprint and the model now, so the first turn doesn't wait for them. Never raises."""
        try:
            await asyncio.get_running_loop().run_in_executor(self._pool, self._warm)
        except Exception as exc:
            log.warning("Voice lock warm-up failed (%s)", type(exc).__name__)

    def has_voiceprint(self) -> bool:
        return (_profile_dir(self.voice_dir, self.profile) / EMBEDDING_FILE).is_file()

    def start_warm_up(self) -> None:
        """warm_up() in the background, kept so it isn't collected half-way."""
        if self.warming is None or self.warming.done():
            self.warming = asyncio.ensure_future(self.warm_up())

    def _warm(self) -> None:
        if self._voiceprint() is not None:
            self.verifier.embed(np.zeros(SAMPLE_RATE, dtype=np.float32), SAMPLE_RATE)

    def _other_person(self, unit: np.ndarray) -> str | None:
        """The best other enrolled person scoring at or above the threshold, or None. Never the owner or ARVEX."""
        best, best_score = None, self.threshold
        try:
            folders = [p for p in self.voice_dir.iterdir() if p.is_dir() and p.name not in (self.profile, *NOT_PEOPLE)]
        except OSError:
            return None
        for folder in folders:
            try:
                vector = np.asarray(np.load(folder / EMBEDDING_FILE, allow_pickle=False), dtype=np.float32).reshape(-1)
            except (OSError, ValueError):
                continue
            norm = float(np.linalg.norm(vector))
            if vector.shape != unit.shape or not np.isfinite(norm) or norm == 0.0:
                continue
            score = float(np.dot(unit, vector / norm))
            if np.isfinite(score) and score >= best_score:
                best, best_score = folder.name, score
        return best

    def _voiceprint(self) -> np.ndarray | None:
        path = _profile_dir(self.voice_dir, self.profile) / EMBEDDING_FILE
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            self._print = None
            return None
        with self._lock:
            if self._print is not None and self._print[0] == stamp:
                return self._print[1]
            vector = np.asarray(np.load(path, allow_pickle=False), dtype=np.float32).reshape(-1)
            norm = float(np.linalg.norm(vector))
            if vector.size == 0 or not np.isfinite(norm) or norm == 0.0:
                raise ValueError("bad voiceprint")
            self._print = (stamp, vector / norm)
            return self._print[1]

    def _score(self, audio: np.ndarray, trigger: str) -> SpeakerResult:
        try:
            samples = np.asarray(audio, dtype=np.float32).reshape(-1)
            if _speech_seconds(samples, SAMPLE_RATE) < self.min_seconds:
                return _unknown(trigger, "too_short")
            known = self._voiceprint()
            if known is None:
                return _unknown(trigger, "no_voiceprint")
            vector = np.asarray(self.verifier.embed(samples, SAMPLE_RATE), dtype=np.float32).reshape(-1)
            norm = float(np.linalg.norm(vector))
            if vector.shape != known.shape or not np.isfinite(norm) or norm == 0.0:
                return _unknown(trigger, "error")
            score = float(np.dot(vector / norm, known))
            if not np.isfinite(score):
                return _unknown(trigger, "error")
            if score >= self.threshold:
                return SpeakerResult("match", trigger, score, "ok")
            who = self._other_person(vector / norm)  # family or a known guest (#254); still a no_match for the lock
            role = role_of(self.voice_dir, who) if who else None
            return SpeakerResult("no_match", trigger, score, "ok", speaker=who, role=role)
        except VoiceIdError:
            return _unknown(trigger, "not_installed")
        except Exception as exc:  # a crash in the model or a bad file: fail closed, say only the type
            log.warning("Voice lock could not check a voice (%s)", type(exc).__name__)
            return _unknown(trigger, "error")
