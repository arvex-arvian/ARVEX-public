"""The face opening again on its new screen after a move (#1964), with every wait bounded.

The face window plays ARVEX's voice, so "Moving to the top screen." waits (bounded) for the new face to connect
before it is spoken; the reopen itself runs in a task that a later move and "close all screens" wait for, so a
window never opens after the close. A reopen that hangs (a browser that never returns) is given up on and logged;
when it returns later it closes the face it opened, and a newer reopen waits for that, so one face is left.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

log = logging.getLogger("arvex.skills.face_screen")  # the face move's lines stay under the skill's name

FACE_BACK_WAIT = 15.0  # like FACE_REOPEN_WAIT_SECONDS: the browser and the face page take a few seconds
EXITED_PAUSE = 0.05  # the close waited until the old window and its WebView2 had exited (arvex/window_close.py)


class FaceReopen:
    """The one face reopen in flight, if any."""

    def __init__(self) -> None:
        self.task: asyncio.Task[None] | None = None
        self._turn = 0  # bumped by each start and each give-up: a reopen from an older turn is out of date

    def start(self, reopen: Callable[[], object], close: Callable[[], object], pause: float, number: int,
              started: float) -> None:
        self._turn += 1
        before = self.task if self.task is not None and not self.task.done() else None
        self.task = asyncio.create_task(self._open_again(before, self._turn, reopen, close, pause, number, started))

    async def settled(self, give_up: bool = True) -> bool:
        """Wait (at most FACE_BACK_WAIT s) for the last reopen to finish; False when it is still running then.
        `give_up`: the caller goes ahead (the next move, "close all screens"), so a face that opens later is closed."""
        task = self.task
        if task is None or task.done():
            return True
        try:  # shielded: a cancelled reply or a timeout must not stop the face from opening
            await asyncio.wait_for(asyncio.shield(task), FACE_BACK_WAIT)
        except asyncio.TimeoutError:
            log.warning("The face is still opening after %.0f s; going on without it.", FACE_BACK_WAIT)
            if give_up:
                self._turn += 1  # that reopen is out of date now
            return False
        return True  # _open_again logs its own failures and never raises

    def cancel(self) -> None:
        """On shutdown: drop a reopen still waiting (a browser already starting is left to finish)."""
        if self.task is not None and not self.task.done():
            self.task.cancel()

    async def face_back(self, hub: object) -> None:
        """Wait (bounded) until the reopened face is connected, so the reply to the move can be heard."""
        deadline = time.monotonic() + FACE_BACK_WAIT
        if not await self.settled(give_up=False) or hub is None:  # the reply only waits; this face still counts
            return
        connected = getattr(hub, "connected", None)
        if connected is None or getattr(hub, "has_clients", True):
            return
        try:
            await asyncio.wait_for(connected.wait(), max(0.0, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            log.info("The face didn't connect again in time; replying anyway.")

    async def _open_again(self, before: asyncio.Task[None] | None, turn: int, reopen: Callable[[], object],
                          close: Callable[[], object], pause: float, number: int, started: float) -> None:
        if before is not None:  # a hung reopen closes its late face first. Unbounded: settled() bounds every
            await asyncio.wait({before})  # wait on this task, and a browser thread can't be stopped anyway
        try:
            await asyncio.sleep(pause)  # lets the browser let go of its profile first
            if turn != self._turn:
                return  # a newer move or "close all screens" went ahead: this face belongs nowhere now
            await asyncio.to_thread(reopen)
            if turn != self._turn:
                log.warning("The face opened on screen %d too late; closing it again.", number)
                await asyncio.to_thread(close)
                return
        except Exception as exc:  # noqa: BLE001 - the choice is saved, so the next start opens it there
            log.warning("Couldn't open the face on screen %d (%s).", number, type(exc).__name__)
            return
        log.info("Face opening on screen %d, %.1f s after the command.", number, time.monotonic() - started)
