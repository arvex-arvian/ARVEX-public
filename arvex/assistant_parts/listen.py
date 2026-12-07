"""One listen turn: the words, their voice check, the numbers-only Heard line and unknown voices (#1855, stage 7
of #1630).

`SAID_SPOKEN_SECRET` and `segment_levels` live on `arvex.assistant` (a test patches `segment_levels` there) and are
read through `_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import logging
import time

import numpy as np

from ..audio import SAMPLE_RATE
from ..hub import LISTENING, THINKING
from ..skills import Heard
from ..speakergate import SpeakerCheck as GateCheck
from ..vault.redact import MASK
from ..voiceid import SpeakerCheck
from .constants import LISTEN, OFF
from .helpers import _assistant, _is_meaningful

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class ListenMixin:
    """`Assistant` methods that listen for one utterance and hand over its voice check."""

    def _take_check(self) -> SpeakerCheck | None:
        """The voice check of the utterance _listen just returned. Taken once, so it can't carry to another turn."""
        check, self._turn_check = self._turn_check, None
        return check

    async def _listen(self, timeout: float, follow_up: bool = False, barge_in: bool = False,
                      trigger: str = "wake") -> str:
        """Listen for one utterance. Its voice check is left for _take_check(); `trigger` is how the turn began.

        A "hotkey" turn is trusted by the speaker gate: whoever speaks is the user (#253)."""
        return (await self._hear(timeout, follow_up, barge_in, trigger=trigger)).text

    async def _hear(self, timeout: float, follow_up: bool = False, barge_in: bool = False,
                    detail: str = "", trigger: str = "wake") -> Heard:
        """One listen turn: the words and the audio they came from (no audio if typed, silent or stopped)."""
        self._turn_check = None
        self._typed_trigger = None
        self._stop_heard = False
        self._mic_stalled = False
        if not self.can_listen:
            await self.hub.send_error("The microphone is off. Type your message instead.")
            return Heard(reason="microphone off")
        loop = asyncio.get_running_loop()
        self._heard_confidence = None
        self._listen_deadline = time.monotonic() + timeout
        first = True
        ignored = ""  # why the last clip was skipped, if it was: what the log says when the deadline ends the turn
        while True:
            self._heard_at = self._transcribed_at = None  # only the clip this returns may time the turn (#2004)
            await self.hub.set_state(LISTENING, "follow-up" if follow_up else detail)
            self._listen_future = loop.create_future()
            self._listen_segmenter.reset()
            self._set_mode(LISTEN, cut_in=barge_in and first)
            if barge_in and first:  # the words that cut ARVEX off were heard already
                for frame in [*self._barge.pre_roll(), *self._barge_backlog]:
                    segment = self._listen_segmenter.process(frame)
                    if segment is not None:  # they already finished saying it
                        self._listen_future.set_result(segment)
                        break
                self._barge_backlog = []
            if first:
                # The echo guard after unmuting mustn't eat into the time the user has to start talking.
                self._listen_deadline += max(0.0, self._ignore_mic_until - time.monotonic())
            audio = None
            self._begin_quick_turn()  # partials may end this pass early, once the words stop changing (#1980)
            try:
                audio = await self._await_speech(self._listen_future)
            finally:
                self._end_quick_turn(audio)
                self._listen_future = None
                self._set_mode(OFF)
            if isinstance(audio, str):  # the user typed instead of speaking
                self._turn_check = self._text_check(self._typed_trigger or "typed")
                return Heard(audio, reason="turn")
            if audio is None:
                if self._stop_heard:
                    return Heard(stopped=True, reason="stopped")
                if self._mic_stalled:
                    return Heard(reason="mic stalled")
                return Heard(reason=ignored or "no speech before timeout")
            self._heard_at = time.monotonic()
            who = self.speaker_gate.begin(audio, trigger == "hotkey")
            own = self.own_voice.begin(audio, self.own_voice.now(), who.vector if who is not None else None)
            await self.hub.set_state(THINKING, "transcribing")
            # The voice is scored on this same segment while speech to text runs; only a tool call waits for it.
            self._turn_check = self._start_check(audio, trigger)
            try:
                text = await self._transcribe(audio)
                self._transcribed_at = time.monotonic()
                if self._typed_trigger is None:  # typed text that cut in is a typed turn: no Heard line
                    self._log_heard(audio, self._heard_confidence)
                # Typed text that cut in while transcribing is the turn now, never ARVEX's own echo.
                echo = await own.verdict(text) if own is not None and self._typed_trigger is None else None
                stranger = await self._unknown_voice(who) if echo is None and self._typed_trigger is None else False
            finally:
                if own is not None:
                    own.cancel()
                if who is not None:
                    who.cancel()
            if echo is not None:
                # ARVEX's own voice: listen on with the same deadline, so the follow-up timer isn't extended.
                log.info("ignored ARVEX's own voice (%s)", echo)
                ignored, first = "own voice ignored", False
                continue
            if stranger:  # nobody enrolled: no turn, no reply, and the same deadline
                ignored, first = "unknown voice ignored", False
                continue
            if self._typed_trigger is not None:  # typed text cut in while transcribing: that is the turn now
                self._turn_check = self._text_check(self._typed_trigger)
                self._heard_at = self._transcribed_at = None  # timed as typed, never from the clip it replaced (#2004)
            if text == MASK:  # a saved password was spoken: drop the whole turn, nothing is kept or shown (#371)
                log.info("Dropped a turn: a saved password was spoken")
                await self._say(_assistant().SAID_SPOKEN_SECRET)
                return Heard(reason="turn dropped")
            log.debug("Transcript: %r", text)  # never "Heard:", the numbers-only line the bug dashboard reads
            if self._stop_heard:
                return Heard(stopped=True, reason="stopped")
            if not _is_meaningful(text):
                return Heard(reason="filler/empty transcript")
            return Heard(text, audio, reason="turn")

    def _log_heard(self, audio: np.ndarray, confidence: float | None) -> None:
        """One numbers-only INFO line per spoken turn (#922): how loud and clear, never the words. Never raises."""
        try:
            peak, average = _assistant().segment_levels(audio)
            model = getattr(self.transcriber, "model_name", None)
            log.info("Heard: speech %.1f s, mic peak %.2f, mic average %.2f, room %.3f, confidence %s, model %s",
                     audio.size / SAMPLE_RATE, peak, average, self._noise.value,
                     "n/a" if confidence is None else f"{confidence:.2f}",
                     model if isinstance(model, str) and model else "n/a")
        except Exception:
            log.warning("Couldn't log the mic level of a turn", exc_info=True)

    async def _unknown_voice(self, who: GateCheck | None) -> bool:
        """True if the segment's voice is nobody enrolled (it is logged and sent to the face). Never raises."""
        if who is None:
            return False
        ignored = await who.verdict()
        if ignored is None:
            return False
        try:
            await self.hub.broadcast(self.speaker_gate.event())
        except Exception:
            log.warning("Couldn't tell the face about an ignored voice", exc_info=True)
        return True
