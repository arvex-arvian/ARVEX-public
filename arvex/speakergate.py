"""Only listen to enrolled voices: drop a segment whose voice is nobody ARVEX knows (#253).

For each segment, `SpeakerGate.begin` starts one voiceprint of its first 1.5 s in a worker thread before speech
to text, so the two overlap. After speech to text, `SpeakerCheck.verdict` waits at most `WAIT_SECONDS` more and says
whether to drop the segment. Anything unsure passes: no verifier, a short clip, a crash, a timeout, no profile
on disk. A drop is remembered in memory only (time, score, media flag): never audio, never text.

The hotkey is proof of who is there, so those turns are `trusted`. See docs/design/voice-id.md.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE
from .media import MediaProbe, NoMedia
from .ownvoice import SELF_PROFILE, _unit
from .speakergate_types import ANYONE, ENROLLED, MODES, GateConfig, Ignored, _consume, _Scored  # moved (#1733)
from .voiceid import EMBEDDING_FILE, PROFILE, SpeakerVerifier

log = logging.getLogger(__name__)

CLIP_SECONDS = 1.5  # how much of a segment is scored
MIN_SECONDS = 0.6  # a shorter clip ("yes") is too thin to score and always passes
WAIT_SECONDS = 0.3  # after speech to text; then fail open
KEPT = 5  # ignored voices remembered


class SpeakerCheck:
    """One segment's voice check, started before speech to text."""

    def __init__(self, gate: SpeakerGate, task: asyncio.Task, media: bool) -> None:
        self._gate = gate
        self._task = task
        self._media = media

    def cancel(self) -> None:
        self._task.cancel()

    async def vector(self) -> np.ndarray | None:
        """The voiceprint of the clip (for the own-voice check to reuse), or None if it failed."""
        try:
            return (await asyncio.shield(self._task)).vector
        except asyncio.CancelledError:
            raise
        except Exception:
            return None

    async def verdict(self) -> Ignored | None:
        """`Ignored` if the voice is nobody enrolled, else None. Waits at most WAIT_SECONDS; never raises."""
        try:
            done, _ = await asyncio.wait({self._task}, timeout=WAIT_SECONDS)
            if not done:
                self._gate.warn_once("The voice check was too slow; listening to anyone for now.")
                return None
            scored = self._task.result()
        except asyncio.CancelledError:
            raise
        except Exception:
            self._gate.warn_once("The voice check failed; listening to anyone.")
            return None
        if scored.score is None:
            return None
        log.debug("Voice check took %.0f ms", scored.seconds * 1000)
        return self._gate.judge(scored.score, self._media)


class SpeakerGate:
    def __init__(self, config: GateConfig | None = None, verifier: SpeakerVerifier | None = None,
                 voice_dir: Path | None = None, media: MediaProbe | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.config = config or GateConfig()
        self._verifier = verifier
        self._voice_dir = voice_dir
        self._media = media or NoMedia()
        self._clock = clock
        self._mode = self.config.mode if self.config.mode in MODES else ANYONE
        self._ignored: deque[Ignored] = deque(maxlen=KEPT)
        self._profiles: dict[str, tuple[int, np.ndarray | None]] = {}  # name -> (file mtime, embedding)
        self._profiles_lock = threading.Lock()  # _profile runs in worker threads and on the loop
        self._warned = False
        if self._mode == ENROLLED and not self.has_verifier:
            self.warn_once("Voice checking needs torch and speechbrain; listening to anyone.")

    @property
    def media(self) -> MediaProbe:
        """Whether the PC is playing sound; shared with the TV duck (#85) so only one probe polls."""
        return self._media

    # --- state ------------------------------------------------------------
    @property
    def has_verifier(self) -> bool:
        return self._verifier is not None and self._voice_dir is not None

    @property
    def mode(self) -> str:
        return self._mode if self.has_verifier else ANYONE

    def set_mode(self, mode: str) -> bool:
        """Switch for this session. False if it can't be done (enrolled needs a verifier and a `dilshan` profile)."""
        if mode not in MODES:
            return False
        if mode == ENROLLED and not (self.has_verifier and self._profile(PROFILE) is not None):
            return False
        self._mode = mode
        return True

    @property
    def ignored(self) -> list[Ignored]:
        """The last few ignored voices, newest first."""
        return list(reversed(self._ignored))

    def event(self) -> dict:
        """The hub message for the face: the whole list each time, no audio, text or names.

        The thresholds head the debug panel (#898); None when voice checking isn't installed."""
        on = self.has_verifier
        return {"type": "voices_ignored",
                "items": [{"at": i.at, "score": i.score, "media": i.media} for i in self.ignored],
                "threshold": self.config.threshold if on else None,
                "media_threshold": self.config.media_threshold if on else None}

    def now(self) -> float:
        return self._clock()

    def warn_once(self, message: str) -> None:
        if not self._warned:
            self._warned = True
            log.warning(message)

    # --- the check --------------------------------------------------------
    def begin(self, audio: np.ndarray, trusted: bool = False) -> SpeakerCheck | None:
        """Start scoring a segment. None: let it through unchecked."""
        if trusted or self.mode != ENROLLED or len(audio) < MIN_SECONDS * SAMPLE_RATE:
            return None
        try:
            media = self._media.playing() is True
        except Exception:
            media = False
        clip = np.array(audio[: int(CLIP_SECONDS * SAMPLE_RATE)], dtype=np.float32)
        task = asyncio.create_task(asyncio.to_thread(self._score, clip))
        task.add_done_callback(_consume)
        return SpeakerCheck(self, task, media)

    def judge(self, score: float, media: bool) -> Ignored | None:
        if score >= (self.config.media_threshold if media else self.config.threshold):
            return None
        ignored = Ignored(self._clock(), round(float(score), 2), media)
        self._ignored.append(ignored)
        log.info("ignored an unknown voice (score %.2f)", ignored.score)  # never the transcript
        return ignored

    def _score(self, clip: np.ndarray) -> _Scored:
        """Blocking, in a worker thread."""
        began = time.monotonic()
        heard = _unit(self._verifier.embed(clip, SAMPLE_RATE))
        if heard is None:
            return _Scored(None, None)
        scores = [float(heard @ vector) for vector in self._enrolled() if vector.shape == heard.shape]
        return _Scored(heard, max(scores) if scores else None, time.monotonic() - began)

    def _enrolled(self) -> list[np.ndarray]:
        try:
            names = [p.name for p in Path(self._voice_dir).iterdir() if p.is_dir() and p.name != SELF_PROFILE]
        except OSError:
            return []
        return [vector for vector in (self._profile(name) for name in names) if vector is not None]

    def _profile(self, name: str) -> np.ndarray | None:
        if not self.has_verifier:
            return None
        path = Path(self._voice_dir) / name / EMBEDDING_FILE
        with self._profiles_lock:
            try:
                stamp = path.stat().st_mtime_ns
            except OSError:
                self._profiles.pop(name, None)
                return None
            cached = self._profiles.get(name)
            if cached is None or cached[0] != stamp:
                try:
                    cached = (stamp, _unit(np.load(path)))
                except (OSError, ValueError):
                    cached = (stamp, None)
                self._profiles[name] = cached
            return cached[1]
