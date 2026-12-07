"""Listening in the assistant: one capture, speech to text and waiting for speech (#1785, stage 3 of #1630).

Module constants that tests patch on `arvex.assistant` are read through `_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import logging
import time

import numpy as np

from ..stt import Transcript
from .constants import LISTEN, OFF
from .helpers import _assistant, _cancel
from .types import Capture

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class CaptureMixin:
    """`Assistant` methods that record one utterance, turn it into text and wait for it."""

    async def capture(self, timeout: float) -> Capture | None:
        """Record one segment from the mic with the listening segmenter, with no speech to text (guided enrolment).

        None if nobody started talking within `timeout` seconds, or there is no microphone. Levels go to the face
        as in a normal turn. The audio stays in memory: the caller owns it and must never log or send it. A new
        trigger (stop, kill switch) cancels the turn that called this, and the mic goes back to off either way.
        """
        if not self.can_listen:
            return None
        if self._listen_future is not None:  # one listener at a time: a second would take over the first's future
            raise RuntimeError("already listening")
        self._listen_deadline = time.monotonic() + timeout
        self._listen_future = asyncio.get_running_loop().create_future()
        self._listen_segmenter.reset()
        noise_floor = self._listen_segmenter.noise_floor  # the room before the clip, not the speech in it
        self._set_mode(LISTEN)
        self._listen_deadline += max(0.0, self._ignore_mic_until - time.monotonic())
        try:
            # The mic router ends it at the deadline; this bound is for a mic that stopped sending frames.
            audio = await asyncio.wait_for(self._listen_future, max(0.0, self._listen_hard_limit() - time.monotonic()))
        except asyncio.TimeoutError:
            return None
        finally:
            self._listen_future = None
            self._set_mode(OFF)
        return None if audio is None else Capture(audio, noise_floor)

    async def _transcribe(self, audio: np.ndarray) -> str:
        """Speech to text, which stop or typed text can cut short."""
        job = asyncio.create_task(asyncio.wait_for(self._scored(audio), _assistant().TRANSCRIBE_TIMEOUT))
        waiter = asyncio.create_task(self.events.get())
        self._heard_confidence = None
        try:
            while True:
                done, _ = await asyncio.wait({job, waiter}, return_when=asyncio.FIRST_COMPLETED)
                if job in done:
                    try:
                        heard = job.result()
                    except Exception:
                        log.exception("Speech to text failed")
                        await self.hub.send_error("I couldn't make out what you said. Please try again.")
                        return ""
                    self._heard_confidence = heard.confidence
                    return heard.text.strip()
                event = waiter.result()
                waiter = asyncio.create_task(self.events.get())
                if event.kind == "stop":
                    self._stop_heard = True
                    return ""
                if event.kind == "ask":
                    self._typed_trigger = event.trigger or "typed"
                    return event.text
                # Another hotkey press or wake word while transcribing: keep going.
        finally:
            await _cancel(job)
            await self._cancel_waiter(waiter)

    async def _scored(self, audio: np.ndarray, hint: str = "") -> Transcript:
        """Speech to text with its confidence; a transcriber that doesn't score gives None (never checked)."""
        scored = getattr(self.transcriber, "transcribe_scored", None)
        if scored is not None:
            return await (scored(audio, hint=hint) if hint else scored(audio))
        text = await (self.transcriber.transcribe(audio, hint=hint) if hint else self.transcriber.transcribe(audio))
        return Transcript(text, None)

    def _listen_hard_limit(self) -> float:
        """Monotonic time after which a listen turn ends even mid-speech (mic stopped sending frames)."""
        return self._stall_limit(self._listen_deadline)

    def _stall_limit(self, deadline: float) -> float:
        """When a listen that started speech by `deadline` ends anyway: the mic stopped sending frames mid-speech.

        One bound for a listen turn (#1398) and a confirmation answer (#2221). A live mic always ends sooner: the
        segmenter cuts any utterance at max_seconds."""
        return deadline + self._listen_segmenter.config.max_seconds + _assistant().LISTEN_STALL_GRACE

    async def _await_speech(self, future: asyncio.Future):
        """Wait for an utterance, while still honouring typed text (returned as str) and stop."""
        waiter = asyncio.create_task(self.events.get())
        try:
            while True:
                done, _ = await asyncio.wait({future, waiter}, timeout=0.1, return_when=asyncio.FIRST_COMPLETED)
                if future in done:
                    return future.result()
                if waiter not in done:
                    # Give up if nobody started talking in time, even if the mic stopped sending audio.
                    if not self._listen_segmenter.in_speech and time.monotonic() > self._listen_deadline:
                        return None
                    if time.monotonic() > self._listen_hard_limit():  # mid-speech, and no frames since
                        log.warning("microphone stopped sending audio mid-utterance")
                        self._mic_stalled = True
                        return None
                    continue
                event = waiter.result()
                waiter = asyncio.create_task(self.events.get())
                if event.kind == "stop":
                    self._stop_heard = True
                    return None
                if event.kind == "ask":
                    self._typed_trigger = event.trigger or "typed"
                    return event.text
                # Another hotkey press or wake word while already listening: keep listening.
        finally:
            await self._cancel_waiter(waiter)
