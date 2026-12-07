"""The assistant's voice and ears for a spoken confirmation."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from ..confirm import ERROR, ESCAPE, FAILED, PHONE, PLAYED, SILENCE, SPEECH, TAP, TYPED
from ..confirm import Heard as Answer  # what a confirmation question heard; skills.Heard is a listen turn
from ..hub import LISTENING, THINKING
from .constants import CONFIRM_SPEAK_TIMEOUT, LISTEN, OFF, TRANSCRIBE_TIMEOUT

if TYPE_CHECKING:
    from ..assistant import Assistant

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class _ConfirmIO:
    """The assistant's voice and ears for SpokenConfirmer. The mic opens only in hear(), after ask()."""

    POLL_SECONDS = 0.05

    def __init__(self, assistant: Assistant) -> None:
        self.a = assistant

    def _next(self) -> Answer | None:
        """The next hotkey, click, Escape or typed text; a barge-in is only noise here."""
        queue = self.a._confirm_events
        while queue is not None and not queue.empty():
            event = queue.get_nowait()
            if event.kind == "listen":
                if self.a._question_started:  # a tap before the question is heard confirms nothing
                    return Answer(TAP)
                continue
            if event.kind == "stop":
                return Answer(ESCAPE)
            if event.kind == "phone_ok":  # only approve_from_phone puts this here, after the Face ID check
                return Answer(PHONE)
            if event.kind == "ask":
                self.a.events.put_nowait(event)  # it cancels the question, then is a normal request
                return Answer(TYPED, event.text)
        return None

    def _queue_line(self, line: str) -> asyncio.Future | None:
        speak = self.a._speak_inline
        if speak is None:
            return None
        done = asyncio.get_running_loop().create_future()
        speak(line, done)
        return done

    async def ask(self, line: str) -> Answer:
        done = self._queue_line(line)
        if done is None:
            return Answer(FAILED)
        waited = 0.0
        while not done.done():
            early = self._next()
            if early is not None:  # an answer while still asking cuts the question short
                await self.a.hub.stop_audio()
                return early
            if waited > CONFIRM_SPEAK_TIMEOUT:
                return Answer(FAILED)
            await asyncio.wait({done}, timeout=self.POLL_SECONDS)
            waited += self.POLL_SECONDS
        return Answer(PLAYED if done.result() else FAILED)

    async def say(self, line: str) -> None:
        try:
            done = self._queue_line(line)
            if done is not None:
                await asyncio.wait_for(asyncio.shield(done), CONFIRM_SPEAK_TIMEOUT)
        except Exception as exc:  # a line that cannot be spoken still leaves the tool unrun
            log.warning("Confirmation line not spoken: %s", type(exc).__name__)

    async def hear(self, timeout: float) -> Answer:
        a = self.a
        future = None
        if a.can_listen:
            future = asyncio.get_running_loop().create_future()
            a._listen_future = future
            a._listen_deadline = float("inf")  # the deadline below runs on the assistant's clock
            a._set_mode(LISTEN)
        deadline = a._clock() + timeout + max(0.0, a._ignore_mic_until - time.monotonic())
        # #2221 (as #1398 for a listen turn): a mic that stops mid-answer leaves in_speech set for ever, so the answer
        # also ends at the longest possible utterance plus a grace. It counts as no answer, never as a yes.
        stalled_at = a._stall_limit(deadline)
        try:
            await a.hub.set_state(LISTENING, "confirm")
            while True:
                early = self._next()
                if early is not None:
                    return early
                if future is not None and future.done():
                    break
                if a._clock() >= deadline and not a._listen_segmenter.in_speech:
                    return Answer(SILENCE)
                if a._clock() >= stalled_at:
                    log.warning("microphone stopped sending audio mid-answer to a confirmation")
                    return Answer(SILENCE)
                await asyncio.sleep(self.POLL_SECONDS)
        finally:
            a._listen_future = None
            a._set_mode(OFF)
        audio = future.result()
        if audio is None:
            return Answer(SILENCE)
        speaker = a._start_check(audio, "wake")  # scored beside speech to text; None while voice lock is off (#131)
        await a.hub.set_state(THINKING, "transcribing")
        try:
            text = (await asyncio.wait_for(a.transcriber.transcribe(audio), TRANSCRIBE_TIMEOUT)).strip()
        except Exception as exc:
            log.warning("Speech to text failed during a confirmation: %s", type(exc).__name__)
            return Answer(ERROR)
        return self._next() or Answer(SPEECH, text, speaker)
