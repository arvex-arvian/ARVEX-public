"""The speakerphone bridge's core (#1364, step 8 of `docs/design/phone-calls.md`): turn-taking and the echo guard.

The phone lies on speaker next to the laptop. ARVEX hears the other side through the laptop mic and speaks
through the laptop speakers, so it also hears its own voice coming back through the phone.

- `Bridge` is what the call loop (#2074) talks to: wait for the other side's next turn, speak a line, close.
- `TurnTaker` is the pure part, with no device, thread or clock in it: mic frames in, `Turn`s out. It reuses
  the mic's `SpeechSegmenter` (no second VAD), so a turn ends after TURN_GAP_SECONDS of quiet.
- The echo guard is a gate: from `speaking()` until ECHO_TAIL_SECONDS after `spoke()`, frames never reach the
  segmenter, so ARVEX's own voice is never a turn. An echo canceller (`echo_canceller.EchoCanceller.process`)
  can be passed in as `clean` by the live adapter; this module doesn't import the capture stack.

Nothing here opens a device, keeps audio after a turn is handed over, or logs what the other side said.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np

from ..audio_frames import FRAME_SECONDS, SAMPLE_RATE
from ..audio_noise import SegmenterConfig
from ..audio_segment import SpeechSegmenter
from .safety import is_hang_up

log = logging.getLogger(__name__)

TURN_GAP_SECONDS = 0.7  # trailing silence that ends the other side's turn
ECHO_TAIL_SECONDS = 0.5  # deaf for this long after speak() returns (same as assistant.UNMUTE_GUARD_SECONDS)
NO_ANSWER_SECONDS = 20.0  # no turn starts within this -> "no_answer"
MAX_TURN_SECONDS = 30.0  # segmenter cap; the default 15 s would cut long phone answers mid-sentence

TurnKind = Literal["speech", "no_answer", "hang_up", "closed"]


@dataclass(frozen=True)
class Turn:
    kind: TurnKind
    audio: np.ndarray | None = None
    text: str = ""


class Bridge(Protocol):
    def next_turn(self) -> Turn:
        """Blocks until the other side's turn ends, nobody answers, Dilshan hangs up, or close().

        The timeouts count frames fed, not wall time: an adapter must feed silence for every missing mic frame
        (or bound its own wait by wall time) and must bound a slow transcriber, or this can block forever.
        """

    def speak(self, text: str) -> None:
        """Blocks until playback has finished.

        Deaf from the start of playback until ECHO_TAIL_SECONDS after it, so Dilshan's "ARVEX, hang up" said in
        that window is dropped with the echo; the card's Hang up button is the way to end a call mid-line.
        """

    def close(self) -> None:
        """Idempotent; a waiting next_turn() returns Turn("closed")."""


def _frames(seconds: float) -> int:
    return math.ceil(seconds / FRAME_SECONDS - 1e-9)


class TurnTaker:
    """Mic frames (30 ms, float32) in, the other side's turns out. Time is counted in frames fed, not wall time."""

    def __init__(self, transcribe: Callable[[np.ndarray], str],
                 clean: Callable[[np.ndarray], np.ndarray] | None = None) -> None:
        self.transcribe = transcribe
        self.clean = clean
        self.segmenter = SpeechSegmenter(SegmenterConfig(silence_seconds=TURN_GAP_SECONDS,
                                                         max_seconds=MAX_TURN_SECONDS))
        self._speaking = False
        self._tail = 0  # frames still to ignore after ARVEX stopped speaking
        self._waited = 0  # frames heard with no turn started, toward NO_ANSWER_SECONDS

    @property
    def deaf(self) -> bool:
        return self._speaking or self._tail > 0

    @property
    def level(self) -> float:
        """The other side's level (0..1) for the face; 0 while deaf, so ARVEX's own voice doesn't show."""
        return 0.0 if self.deaf else self.segmenter.level

    def speaking(self) -> None:
        """ARVEX starts talking: drop any half-heard utterance and stop listening, to a hang-up too."""
        self._speaking = True
        self._tail = 0
        self._waited = 0
        self.segmenter.reset()

    def spoke(self) -> None:
        """Playback is done: stay deaf for ECHO_TAIL_SECONDS more of frames, then listen again."""
        self._speaking = False
        self._tail = _frames(ECHO_TAIL_SECONDS)
        self._waited = 0

    def feed(self, frame: np.ndarray) -> Turn | None:
        """One frame; returns a Turn when the other side's turn ends or nobody has answered for too long.

        A transcriber error is raised to the caller; the half-heard turn is already dropped, so the next
        feed() starts clean.
        """
        if self.clean is not None:
            frame = self.clean(frame)  # every frame, so a canceller keeps learning while ARVEX talks
        if self._speaking:
            return None
        if self._tail:
            self._tail -= 1
            return None
        audio = self.segmenter.process(frame)
        if audio is None:
            if not self.segmenter.in_speech:
                self._waited += 1
                if self._waited >= _frames(NO_ANSWER_SECONDS):
                    self._waited = 0
                    log.debug("Call bridge: no turn for %.0f s", NO_ANSWER_SECONDS)
                    return Turn("no_answer")
            return None
        text = self.transcribe(audio).strip()
        if not text:
            return None  # a cough or a click: keep waiting, and keep counting toward no answer
        self._waited = 0
        kind: TurnKind = "hang_up" if is_hang_up(text) else "speech"
        log.debug("Call bridge: %s turn of %.1f s", kind, audio.size / SAMPLE_RATE)
        return Turn(kind, audio, text)
