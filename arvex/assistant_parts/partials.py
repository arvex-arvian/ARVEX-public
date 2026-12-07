"""Quick listening in the listen loop (#1980): cheap partial transcripts while the user talks, and the end of the
turn once their words stop changing (`arvex/audio_endpoint.py` has the rule, `arvex/commands_quick.py` the switch).

Only normal listen turns run partials (`_quick_turn`, set by `_hear`): never wake listening, barge-in, capture or
a yes/no confirmation. Partial text is compared and dropped: never logged, stored, shown or sent anywhere.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

import numpy as np

from .. import commands_quick as quick
from ..audio_endpoint import (
    PARTIAL_EVERY,
    PARTIAL_MAX_SILENCE,
    PARTIAL_MIN_SPEECH,
    PARTIAL_WINDOW,
    SLOW_PARTIAL_SECONDS,
    SLOW_PARTIALS_TO_STOP,
    StableText,
)
from ..audio_frames import SAMPLE_RATE

if TYPE_CHECKING:
    from ..selfstate import SelfState

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name

PARTIAL_TIMEOUT = 5.0  # s: a partial stuck this long stops partials for the turn (the final decode still runs)
FEATURE = "quick listening"


class _QuickTurn:
    """One listen pass: its stable-text rule and the numbers for its log line. A late partial updates only its own."""

    def __init__(self) -> None:
        self.stable = StableText()
        self.partials = 0
        self.total_ms = 0.0
        self.max_ms = 0.0
        self.slow_in_a_row = 0
        self.stopped = False  # the self-guard tripped, or a partial failed
        self.last_start = -1e9  # audio time of the last partial's start


class PartialsMixin:
    """`Assistant` methods that run quick listening's partial transcripts during a listen turn."""

    quick_listening: quick.QuickSetting | None = None
    _quick_turn = False  # only `_hear`'s own listen loop sets it
    _quick: _QuickTurn | None = None
    _partial_task: asyncio.Task | None = None

    def _init_quick(self, self_state: SelfState | None) -> None:
        self.quick_listening = quick.QuickSetting(quick.SETTING_PATH, quick.env_allows())
        self._tell_quick(self_state)

    def _partials_ok(self) -> bool:
        return callable(getattr(self.transcriber, "transcribe_partial", None))

    def _tell_quick(self, self_state: SelfState | None) -> None:
        if self_state is not None and self.quick_listening is not None:
            self_state.features[FEATURE] = self.quick_listening.on and self._partials_ok()

    def _switch_quick(self, on: bool) -> str:
        """ "turn off quick listening" / "turn quick listening back on": what ARVEX says about it."""
        if self.quick_listening is None:
            return quick.QUICK_UNAVAILABLE
        said = self.quick_listening.switch(on, self._partials_ok())
        self._tell_quick(self.self_state)
        return said

    def _begin_quick_turn(self) -> None:
        """A new pass of `_hear`'s listen loop: partials may run, with a fresh rule and fresh numbers."""
        self._quick = _QuickTurn()
        self._quick_turn = True

    def _end_quick_turn(self, audio: object) -> None:
        """No partial starts or ends anything now. One numbers-only line for a spoken segment. Never raises."""
        self._quick_turn = False
        if self._partial_task is not None and not self._partial_task.done():
            self._partial_task.cancel()  # no pending task left behind when the assistant stops
        turn = self._quick
        if turn is None or not isinstance(audio, np.ndarray):
            return
        try:
            log.info("Listen turn ended: %s after %.1f s; %d partials, %d ms total, max %d ms",
                     self._listen_segmenter.last_end or "pause", audio.size / SAMPLE_RATE, turn.partials,
                     round(turn.total_ms), round(turn.max_ms))
        except Exception:  # runs in _hear's finally: a log problem must never end the turn
            log.warning("Couldn't log how a listen turn ended", exc_info=True)

    def _maybe_partial(self) -> None:
        """Start a partial if the gates pass. Never raises: an optional feature must not look like a dead mic."""
        try:
            self._start_partial()
        except Exception:
            if self._quick is not None:
                self._quick.stopped = True
            log.warning("Quick listening couldn't start a partial; none more this turn.", exc_info=True)

    def _start_partial(self) -> None:
        """Start one partial transcript if every gate passes. Never awaits, so it can't slow the mic."""
        turn, setting, segmenter = self._quick, self.quick_listening, self._listen_segmenter
        future = self._listen_future
        if not self._quick_turn or turn is None or turn.stopped or setting is None or not setting.on:
            return
        if future is None or future.done() or (self._partial_task is not None and not self._partial_task.done()):
            return
        if (not segmenter.in_speech or segmenter.speech_seconds < PARTIAL_MIN_SPEECH
                or segmenter.silent_seconds >= PARTIAL_MAX_SILENCE  # the pause rule is about to end it
                or segmenter.audio_seconds - turn.last_start < PARTIAL_EVERY - 1e-6 or not self._partials_ok()):
            return
        audio = segmenter.tail(PARTIAL_WINDOW)
        if audio is None:
            return
        turn.last_start = segmenter.audio_seconds
        self._partial_task = asyncio.get_running_loop().create_task(
            self._run_partial(audio, segmenter.audio_seconds, segmenter.utterance, future, turn))
        self._partial_task.add_done_callback(_log_crash)

    async def _run_partial(self, audio: np.ndarray, audio_end: float, utterance: int, future: asyncio.Future,
                           turn: _QuickTurn) -> None:
        """One partial; ends the turn when the words have stopped changing. Drops the result of a turn that moved
        on (an echo that was ignored, a new utterance, a confirmation): it may only end the turn it started in."""
        started = time.perf_counter()
        try:
            heard = await asyncio.wait_for(self.transcriber.transcribe_partial(audio), PARTIAL_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the final transcript still runs; only quick listening gives up for this turn
            turn.stopped = True
            log.warning("A quick listening partial failed (%s); no more this turn.", type(exc).__name__)
            return
        seconds = time.perf_counter() - started
        turn.partials += 1
        turn.total_ms += seconds * 1000
        turn.max_ms = max(turn.max_ms, seconds * 1000)
        turn.slow_in_a_row = turn.slow_in_a_row + 1 if seconds > SLOW_PARTIAL_SECONDS else 0
        if turn.slow_in_a_row >= SLOW_PARTIALS_TO_STOP and not turn.stopped:
            turn.stopped = True  # a slow PC (or the fallback model) must not get slower still
            log.info("Quick listening partials are slow (%d ms); none more this turn.", round(seconds * 1000))
        segmenter = self._listen_segmenter
        if (future is not self._listen_future or future.done() or not self._quick_turn or turn is not self._quick
                or segmenter.utterance != utterance or not segmenter.in_speech):
            return
        if turn.stable.note(getattr(heard, "text", "") or "", getattr(heard, "confidence", None), audio_end):
            segment = segmenter.end_now()
            if segment is not None:
                future.set_result(segment)


def _log_crash(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Quick listening partial crashed", exc_info=task.exception())
