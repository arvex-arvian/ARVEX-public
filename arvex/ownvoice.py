"""Ignoring ARVEX's own voice: what the mic hears while ARVEX talks, and just after, is not the user (#252).

One gate for every segment: wake checks, barge-in and follow-up listening all ask `OwnVoiceFilter.begin`
and then `EchoCheck.verdict`. Two checks, both only inside the echo window (while a clip plays and a
moment after):

1. the transcript is close to the last sentences ARVEX said, or
2. the voice sounds like ARVEX's own voiceprint (a synthetic one, built here from fixed lines) and
   not better like Dilshan's. This needs the optional voice-ID packages and fails open without them.

Nothing here is logged beyond "which check fired": never a transcript, a score or an embedding. The only
thing written to disk is ARVEX's own synthetic embedding under `<voice_dir>/arvex/`. See docs/design/voice-id.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz

from .audio import SAMPLE_RATE, decode_audio

# ARVEX's own voiceprint lives in ownvoice_print.py (#1732); imported back so old imports keep working.
from .ownvoice_print import VOICE_FILE, OwnVoiceprint, _is_clone, _unit  # noqa: F401
from .voiceid import SpeakerVerifier

log = logging.getLogger(__name__)

SELF_PROFILE = "arvex"
MIN_TEXT_WORDS = 3  # a "yes" or "no" is inside almost any sentence, so it proves nothing
MIN_VOICE_SECONDS = 1.0  # a shorter clip is too thin for a voiceprint (design note: under ~1 s never matches)
VOICE_WAIT_SECONDS = 0.15  # the voiceprint may add this much after speech to text, then it counts as "not echo"
SYNTH_TIMEOUT = 20.0
KEPT_SENTENCES = 2  # an echo can straddle the sentence that just ended
ENROL_LINES = (
    "Good morning. I am ARVEX, and I am listening whenever you need me.",
    "The weather today looks calm, with a light breeze and clear skies over the city.",
    "I have checked your calendar, and nothing important is waiting for you this afternoon.",
    "Your message has been sent, and I will let you know as soon as there is a reply.",
    "Shall I read the rest of it aloud, or would you rather keep it for later?",
)


@dataclass(frozen=True)
class OwnVoiceConfig:
    window_seconds: float = 1.5  # ARVEX_ECHO_WINDOW_SECONDS; 0 turns the whole gate off
    text_score: float = 80.0  # a transcript this close to what was said is ARVEX hearing itself
    arvex_threshold: float = 0.6  # ARVEX_SELF_VOICE_THRESHOLD, cosine; a placeholder until tuned on the PC


class EchoCheck:
    """One segment's verdict, started before speech to text so the voiceprint overlaps with it."""

    def __init__(self, owner: OwnVoiceFilter, voice: asyncio.Task | None) -> None:
        self._owner = owner
        self._voice = voice

    def cancel(self) -> None:
        if self._voice is not None:
            self._voice.cancel()

    async def verdict(self, text: str) -> str | None:
        """"text" or "voiceprint" if the segment was ARVEX's own voice, else None."""
        try:
            if self._owner.text_echo(text):
                return "text"
            if self._voice is None:
                return None
            try:
                heard = await asyncio.wait_for(self._voice, VOICE_WAIT_SECONDS)
            except asyncio.TimeoutError:  # too slow: fail open
                return None
            return "voiceprint" if heard else None
        finally:
            self.cancel()


class OwnVoiceFilter(OwnVoiceprint):
    def __init__(self, config: OwnVoiceConfig | None = None, verifier: SpeakerVerifier | None = None,
                 voice_dir: Path | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config or OwnVoiceConfig()
        self._verifier = verifier
        self._voice_dir = voice_dir
        self._clock = clock
        self._sentences: list[str] = []
        self._playing = 0
        self._last_start: float | None = None
        self._last_end: float | None = None
        self._lock = threading.Lock()  # the model is used by the enrolment and by the listening thread
        self._enrol_lock: asyncio.Lock | None = None
        self._voice_key = ""
        self._ready_key: str | None = None  # the voice the cached embedding was made from
        self._arvex: np.ndarray | None = None
        self._dilshan: tuple[int, np.ndarray | None] | None = None  # (file mtime, embedding)
        self._warned = False

    # --- the clock of ARVEX's own speech ---------------------------------
    def now(self) -> float:
        return self._clock()

    def clip_started(self, sentence: str = "") -> None:
        self._playing += 1
        self._last_start = self._clock()
        sentence = sentence.strip()
        if sentence:
            self._sentences = [*self._sentences, sentence][-KEPT_SENTENCES:]

    def clip_ended(self) -> None:
        """Also for a clip that was stopped or cut off."""
        self._playing = max(0, self._playing - 1)
        self._last_end = self._clock()

    def in_window(self, seg_start: float, seg_end: float) -> bool:
        """True if a segment from `seg_start` to `seg_end` overlaps ARVEX speaking or the moment after."""
        if self.config.window_seconds <= 0 or self._last_start is None or seg_end < self._last_start:
            return False
        if self._playing:
            return True
        return self._last_end is not None and seg_start <= self._last_end + self.config.window_seconds

    # --- the checks -------------------------------------------------------
    def text_echo(self, text: str) -> bool:
        playing = " ".join(self._sentences)
        # partial_ratio matches the shorter string inside the longer one, so a short reply ("Okay.")
        # would swallow a real command that starts with the same word: both sides need enough words.
        if len(playing.split()) < MIN_TEXT_WORDS or len(text.split()) < MIN_TEXT_WORDS:
            return False
        return fuzz.partial_ratio(text.lower(), playing.lower()) >= self.config.text_score

    def begin(self, audio: np.ndarray, ended_at: float,
              embedding: Callable[[], Awaitable[np.ndarray | None]] | None = None) -> EchoCheck | None:
        """Start checking a segment that ended at `ended_at` (this filter's clock). None: outside the window.

        `embedding` is the speaker gate's voiceprint of the same clip (#253): reused, so the model runs once.
        """
        seg_start = ended_at - len(audio) / SAMPLE_RATE
        if not self.in_window(seg_start, ended_at):
            return None
        voice = None
        if self._voice_ready() and len(audio) >= MIN_VOICE_SECONDS * SAMPLE_RATE:
            if embedding is not None:
                voice = asyncio.create_task(self._shared_echo(audio, embedding))
            else:
                voice = asyncio.create_task(asyncio.to_thread(self.voice_echo, audio))
            voice.add_done_callback(_consume)
        return EchoCheck(self, voice)

    async def enrol_self(self, synthesize: Callable[[str], Awaitable[bytes]], key: str) -> bool:
        """Build the `arvex` voiceprint for the voice `key` unless it is already built. True if it is ready.

        Sends only ARVEX's own fixed lines to the voice already in use; no microphone audio.
        """
        self.set_voice(key)
        if not self.has_verifier or _is_clone(key):
            return False  # the clone is Dilshan's own timbre, so a voiceprint would drop his real speech
        if self._enrol_lock is None:
            self._enrol_lock = asyncio.Lock()
        async with self._enrol_lock:
            if key != self._voice_key:
                return False  # the voice changed again while this waited
            folder = Path(self._voice_dir) / SELF_PROFILE
            if await asyncio.to_thread(self._load_saved, folder, key):
                return True
            try:
                clips = []
                for line in ENROL_LINES:
                    data = await asyncio.wait_for(synthesize(line), SYNTH_TIMEOUT)
                    clips.append(await asyncio.to_thread(decode_audio, data))
                gap = np.zeros(SAMPLE_RATE // 4, dtype=np.float32)
                audio = np.concatenate([part for clip in clips for part in (clip, gap)])
                vector = _unit(await asyncio.to_thread(self._embed, audio))
                if vector is None:
                    raise ValueError("empty embedding")
                await asyncio.to_thread(self._save, folder, key, vector)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # no TTS, no ffmpeg, or the model won't load: check 1 alone
                self._warn_once(f"The voiceprint isn't available ({type(exc).__name__}); using the text check alone.")
                return False
            if key != self._voice_key:
                return False
            self._arvex, self._ready_key = vector, key
            log.debug("ARVEX's own voiceprint is ready")
            return True


def _consume(task: asyncio.Task) -> None:
    """Mark a voiceprint task's outcome as seen, so an abandoned one never logs 'never retrieved'."""
    with contextlib.suppress(asyncio.CancelledError):
        task.exception()
