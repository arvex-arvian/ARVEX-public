"""The wake word in the assistant: hearing a segment while waiting and checking it (#1785, stage 3 of #1630).

Module constants that tests patch on `arvex.assistant` are read through `_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import logging

import numpy as np

from .constants import TALK, WAKE
from .helpers import _assistant, _is_meaningful
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class WakeMixin:
    """`Assistant` methods that check speech heard while waiting for the wake word."""

    async def _feed_wake(self, frame: np.ndarray) -> None:
        segment = self._wake_segmenter.process(frame)
        if segment is not None and self.notes is not None:
            self.notes.heard()
        if self._frame_count % 3 == 0 and self._mode == WAKE:  # while talking the face follows ARVEX's voice
            await self.hub.send_level(self._wake_segmenter.level * 0.5)
        if segment is None or self.transcriber is None:
            return
        if self._wake_busy:
            self._wake_waiting = segment  # a second "Arvex" said while the first was still being checked
            return
        self._wake_busy = True
        self._tasks.append(asyncio.create_task(self._check_wake(segment)))

    async def _check_wake(self, segment: np.ndarray) -> None:
        try:
            while segment is not None:
                if await self._check_one_wake(segment):
                    break  # awake: whatever was said after is for listening, not another wake
                segment, self._wake_waiting = self._wake_waiting, None
                if self._mode not in (WAKE, TALK):
                    break
        finally:
            self._wake_waiting = None
            self._wake_busy = False
            self._tasks = [t for t in self._tasks if not t.done()]

    async def _check_one_wake(self, segment: np.ndarray) -> bool:
        """True if `segment` was the wake word."""
        who = self.speaker_gate.begin(segment)
        own = self.own_voice.begin(segment, self.own_voice.now(), who.vector if who is not None else None)
        try:
            text, confidence = await asyncio.wait_for(self._scored(segment, hint="ARVEX"),
                                                      _assistant().TRANSCRIBE_TIMEOUT)
            if self._mode not in (WAKE, TALK):
                return False
            echo = await own.verdict(text) if own is not None else None
            if echo is not None:
                log.info("ignored ARVEX's own voice (%s)", echo)
                return False
            match = self.wake.match(text)
            rough = False
            if not match.detected and self._asleep and len(text.split()) <= _assistant().SLEEP_WAKE_MAX_WORDS:
                match = self.wake.match(text, threshold=_assistant().SLEEP_WAKE_THRESHOLD)
                rough = match.detected
            if match.detected and await self._unknown_voice(who):
                return False  # the TV said "ARVEX": only a wake that matched ever waits on the voice check
            if match.detected:
                # Only log speech meant for ARVEX, never overheard conversation.
                log.debug("Wake word heard: %r", text)
                # A rough match only wakes it to listen: "Harvey, come here" from the TV never reaches Claude.
                command = match.command if _is_meaningful(match.command) and not rough else ""
                if command:  # "Arvex, what's the time?" is a spoken turn; a wake alone is logged by the listen after
                    self._log_heard(segment, confidence)
                # The wake segment also holds the command, so that is the audio to check; no audio, no check.
                speaker = self._start_check(segment, "wake") if command else None
                self.events.put_nowait(Event("wake", command, confidence=confidence if command else None,
                                             speaker=speaker))
                return True
            if self._asleep:  # how close it came, never what was said: for tuning on the PC
                log.debug("Not the wake word (closest %.0f of %.0f needed)", match.score,
                          _assistant().SLEEP_WAKE_THRESHOLD if len(text.split()) <= _assistant().SLEEP_WAKE_MAX_WORDS
                          else self.wake.threshold)
        except Exception:  # never let a bad transcription kill the wake listener
            log.exception("Wake word check failed")
        finally:
            if own is not None:
                own.cancel()
            if who is not None:
                who.cancel()
        return False
