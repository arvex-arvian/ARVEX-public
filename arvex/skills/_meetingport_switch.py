"""Meetingport's switching: start and stop, the face state, and cover, back, off and on (#1473).

`meetingport.MeetingportSkill` builds on this. Opening the camera and the mic calls stay there.
"""

from __future__ import annotations

import asyncio
import logging

from ..meetingport import webcam as webcam_mod
from ..meetingport.mic import MuteResult
from ._meetingport_words import (
    SAID_ALREADY_COVERED,
    SAID_ALREADY_LIVE,
    SAID_ALREADY_OFF,
    SAID_BACK,
    SAID_BACK_MUTED,
    SAID_COVER,
    SAID_COVER_ENDPOINT,
    SAID_COVER_MIC_ON,
    SAID_NO_DRIVER,
    SAID_NO_WEBCAM,
    SAID_OFF,
    SAID_ON,
    SAY_TIMEOUT,
    SWEEP_SECONDS,
)

log = logging.getLogger("arvex.skills.meetingport")  # the skill's own logger, as before the split


class MeetingportSwitch:
    """Starting, stopping and switching the meeting camera and the mic. Holds no state of its own."""

    async def start(self) -> None:
        """Put back a mic a crash left muted, then open the meeting camera."""
        await self._mic_call(self.mic.recover, False)
        async with self._lock:
            await self._open()

    async def close(self) -> None:
        """On quit: release the webcam and the virtual camera, and put the mic back."""
        self._closed = True
        if self._unhook is not None:
            try:
                self._unhook()
            except Exception as exc:  # noqa: BLE001 - quitting goes on
                log.debug("Meetingport hotkey not removed (%s)", type(exc).__name__)
            self._unhook = None
        for task in [*self._tasks, self._sweeper, self._restore]:
            if task is not None and task is not asyncio.current_task():
                task.cancel()
        await self._shut()
        await self._mic_call(self.mic.restore, False)
        self.state = "off"

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro, name="arvex-meetingport")
        self._tasks.add(task)
        task.add_done_callback(self._done)
        return task

    def _done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("Meetingport task failed", exc_info=task.exception())

    async def _shut(self) -> None:
        pump, self.pump = self.pump, None
        if pump is None:
            return
        webcam_mod.share(None)
        try:
            await asyncio.to_thread(pump.close)
        except Exception as exc:  # noqa: BLE001 - quitting or turning off goes on
            log.warning("Meetingport: closing the camera failed (%s)", type(exc).__name__)

    # -- the face and the mic

    async def _set(self, state: str, reason: str = "") -> None:
        self.state, self.reason = state, reason
        hub = self._ctx.hub if self._ctx is not None else None
        if hub is None:
            return
        mic = self.how if state == "covered" else "none"
        try:
            await hub.broadcast({"type": "meetingport", "state": state, "mic": mic})  # state only, never pixels
        except Exception as exc:  # noqa: BLE001 - a face that can't be told never stops the switch
            log.debug("Meetingport state not sent (%s)", type(exc).__name__)

    async def _sweep(self) -> None:
        while self.state == "covered" and self.how == "app":
            await asyncio.sleep(SWEEP_SECONDS)
            if self.state == "covered":
                await self._mic_call(self.mic.sweep, 0)

    async def _say(self, line: str) -> None:
        try:
            assistant = self._ctx.assistant if self._ctx is not None else None
            if assistant is not None:
                await asyncio.wait_for(assistant.say(line), SAY_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - a timeout or a failed line: the switch already happened
            log.info("Meetingport: a line wasn't spoken (%s)", type(exc).__name__)

    # -- switching

    async def cover(self) -> str:
        async with self._lock:
            if self.state == "covered":
                return SAID_ALREADY_COVERED
            self.wanted = True
            if not await self._open():
                return SAID_NO_DRIVER if self.reason == "driver" else SAID_NO_WEBCAM
            self.mic_stuck = False  # what's still muted stays saved, so the next back unmutes it too
            if self._restore is not None:
                self._restore.cancel()  # covered again before the mic came back: it stays muted
                self._restore = None
            result: MuteResult = await self._mic_call(self.mic.cover, MuteResult("none", False))
            self.how, self.was_muted = result.how, result.was_muted
            self.pump.set_covered(True)  # mic first, so the meeting never hears him under the face
            await self._set("covered")
            log.info("Meetingport: covering (mic %s)", self.how)
            if self.how == "app":
                self._sweeper = self._spawn(self._sweep())
                return SAID_COVER
            return SAID_COVER_ENDPOINT if self.how == "endpoint" else SAID_COVER_MIC_ON

    async def back(self) -> str:
        """Back to the webcam. The mic comes back after the reply is spoken: set `_spoken` then.

        Live with a mic that didn't come back last time: only the unmute is tried again.
        """
        async with self._lock:
            if self.state == "covered":
                if self.pump is not None:
                    self.pump.set_covered(False)
                if self._sweeper is not None:
                    self._sweeper.cancel()
                    self._sweeper = None
                await self._set("live" if self.pump is not None else "off")
                log.info("Meetingport: live again")
            elif self.mic_stuck:
                log.info("Meetingport: trying the mic again")
            else:
                return SAID_ALREADY_LIVE
            self._spoken = asyncio.Event()
            self._restore = self._spawn(self._restore_after_reply())
            return SAID_BACK_MUTED if self.was_muted else SAID_BACK

    async def turn_off(self) -> str:
        if self.state == "covered":
            await self.back()  # the mic still comes back only after the reply
        async with self._lock:
            if self.pump is None and not self.wanted:
                return SAID_ALREADY_OFF
            self.wanted = False
            await self._shut()
            await self._set("off")
        log.info("Meetingport: meeting camera off by voice")
        return SAID_OFF

    async def turn_on(self) -> str:
        async with self._lock:
            self.wanted = True
            if not await self._open():
                return SAID_NO_DRIVER if self.reason == "driver" else SAID_NO_WEBCAM
        return SAID_ON

    def _on_hotkey(self) -> None:
        self._spawn(self.toggle())

    async def toggle(self) -> None:
        """The hotkey: cover or back, with the same line spoken. On back the mic comes back after the line."""
        covering = self.state != "covered" and not self.mic_stuck
        line = await (self.cover() if covering else self.back())
        try:
            await self._say(line)
        finally:
            if not covering:
                self._spoken.set()
