"""The mic in the assistant: mic modes, mute, the mic router, the listen and barge-in feeds (#1785, #1630 stage 3).

Module constants that tests patch on `arvex.assistant` are read through `_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time

import numpy as np

from ..audio import BargeInDetector
from .constants import BARGE, LISTEN, OFF, TALK, WAKE
from .helpers import _assistant
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class MicMixin:
    """`Assistant` methods that read the mic, switch its mode and feed each frame to the current mode."""

    def use_echo_barge_config(self) -> None:
        """With echo cancelling on, cut in sooner and keep more of the first words. Only at startup:
        the new detector starts without the echo level the old one learned."""
        self._plain_barge_config = self._barge.config
        self._barge = BargeInDetector(self._noise, _assistant().ECHO_BARGE_CONFIG, self._barge.voice_check)

    def stop_echo_cancelling(self) -> None:
        """The PC's sound was lost: go back to the plain mic and the cautious barge-in settings."""
        self.echo = None
        self._barge = BargeInDetector(self._noise, self._plain_barge_config, self._barge.voice_check)

    def _set_mode(self, mode: str, cut_in: bool = False) -> None:
        if mode == self._mode:
            return
        previous, self._mode = self._mode, mode
        if self.mic is None:
            return
        # Mute while ARVEX thinks so it doesn't hear itself (or listen only for a barge-in while it talks);
        # clear stale audio when we resume. A user who just cut in is already talking, so no guard then.
        if mode in (WAKE, LISTEN) and (self.mic.muted or previous in (BARGE, TALK)) and not cut_in:
            self._ignore_mic_until = time.monotonic() + _assistant().UNMUTE_GUARD_SECONDS  # don't hear our own echo
        self._apply_mute()
        if not cut_in:  # the user's words after cutting in are already queued
            skip = getattr(self.mic, "skip_queued", None)  # the real mic keeps their timing for echo cancelling
            if skip is not None:
                skip()
            else:
                self.mic.drain()
        self._wake_segmenter.reset()
        self._listen_segmenter.reset()
        if mode == BARGE:
            self._barge.reset()
            self._barged = False
            self._barge_backlog = []

    def _apply_mute(self) -> None:
        """Muted while OFF, except while meeting notes are open: they hear the mic in every mode."""
        if self.mic is not None:
            self.mic.muted = self._mode == OFF and self._notes_mic is None

    async def _mic_router(self) -> None:
        failing = False
        while True:
            try:
                frame = await self.mic.read()
                if self.echo is not None:  # every frame, so the filter's timing never breaks
                    frame = self.echo.process(frame, getattr(self.mic, "last_time", None))
                if getattr(self.mic, "last_ignored", False):
                    continue  # muted, or stale from before the mode changed
                self._frame_count += 1
                if self._notes_mic is not None:  # notes hear the mic in every mode; the device is opened once
                    self._notes_mic.push(frame)
                if time.monotonic() < self._ignore_mic_until:
                    continue
                if self.levels.active:  # never awaits: the chart can't slow the mic
                    self.levels.note(frame)
                if self._mode == LISTEN:
                    await self._feed_listen(frame)
                elif self._mode in (WAKE, TALK):
                    await self._feed_wake(frame)
                elif self._mode == BARGE:
                    self._feed_barge(frame)
                failing = False
            except Exception:  # an unplugged mic must not silently end the wake listener
                if not failing:
                    failing = True
                    log.exception("Reading the microphone failed")
                    with contextlib.suppress(Exception):
                        await self.hub.send_error("I can't hear the microphone. Please check it is plugged in.")
                await asyncio.sleep(_assistant().MIC_RETRY_SECONDS)

    async def _feed_listen(self, frame: np.ndarray) -> None:
        segment = self._listen_segmenter.process(frame)
        if self._frame_count % 2 == 0:
            await self.hub.send_level(self._listen_segmenter.level)
        future = self._listen_future
        if future is None or future.done():
            return
        if segment is not None:
            future.set_result(segment)
        elif not self._listen_segmenter.in_speech and time.monotonic() > self._listen_deadline:
            future.set_result(None)
        else:
            self._maybe_partial()  # quick listening (#1980): never awaits

    def _level_readings(self) -> tuple[float, float, float]:
        """(echo, threshold, room) for the live levels chart: the threshold the current mode judges the mic by."""
        if self._mode == BARGE:
            threshold = self._barge.threshold()
        elif self._mode == LISTEN:
            threshold = self._listen_segmenter.threshold()
        elif self._mode in (WAKE, TALK):
            threshold = self._wake_segmenter.threshold()
        else:
            threshold = 0.0  # muted: nothing is judged
        return self._barge.echo_level(), threshold, self._noise.value

    def _echo_hints(self) -> tuple[float | None, float | None]:
        """The echo canceller's playback level and delay confidence for the barge-in guard (#927)."""
        if self.echo is None:
            return None, None
        return self.echo.playback_echo(), self.echo.delay_confidence

    def _feed_barge(self, frame: np.ndarray) -> None:
        if self._barged:
            self._barge_backlog.append(frame)
        elif not self._clip_playing:
            return  # the face hasn't started the clip yet: there is nothing of ARVEX's voice to judge
        elif self._barge.process(frame, *self._echo_hints()):
            self._barged = True
            log.info("Barge-in: the user started talking, so ARVEX stops.")
            self._post(Event("barge"))
