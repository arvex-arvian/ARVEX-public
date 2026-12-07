"""The desk by itself (#1666): settings, cooldown and the one preset move. `DeskAuto` is the only mover.

Two settings, both off by default: raise the desk to a preset when ARVEX comes out of sleep, lower it to one when
it goes to sleep. Each has its own preset (M1 to M4) and its own cooldown, so the desk doesn't jump every time.
Only a sent press (the bridge answered 200) starts the clock. It never sends `save` and never holds: a wake tap,
then the preset tap 1 s later, 500 ms each (#1945). Nothing is retried: if the bridge or the desk says no, ARVEX
says so once and leaves it. The hooks only start a background task, so ARVEX never waits for the desk.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

log = logging.getLogger("arvex.desk_wake")

Which = Literal["wake", "sleep"]
PRESETS = ("m1", "m2", "m3", "m4")
DEFAULT_COOLDOWN_MIN = 30.0
MAX_COOLDOWN_MIN = 24 * 60.0
NO_MOVE = "I couldn't move the desk, so I've left it."


@dataclass
class DeskAutoSettings:
    wake: bool = False  # desk_up_on_wake
    sleep: bool = False  # desk_down_on_sleep
    wake_preset: str = "m4"
    sleep_preset: str = "m1"
    wake_cooldown: float = DEFAULT_COOLDOWN_MIN * 60  # seconds
    sleep_cooldown: float = DEFAULT_COOLDOWN_MIN * 60

    def on(self, which: Which) -> bool:
        return self.wake if which == "wake" else self.sleep

    def preset(self, which: Which) -> str:
        return self.wake_preset if which == "wake" else self.sleep_preset

    def cooldown(self, which: Which) -> float:
        return self.wake_cooldown if which == "wake" else self.sleep_cooldown


class Mover(Protocol):
    """The desk skill, seen from here: one gated press of a preset."""

    async def press_preset(self, button: str, why: str) -> bool | None:
        """True: the bridge took it. False: it didn't (or the desk is blocked). None: nothing was sent."""
        ...


def _log_failure(task: asyncio.Future[None]) -> None:
    """Read the result so a press that fails after a stop is logged, not 'never retrieved'."""
    if not task.cancelled() and task.exception() is not None:
        log.warning("Desk on wake: the press failed (%s)", type(task.exception()).__name__)


@dataclass
class DeskAuto:
    settings: DeskAutoSettings
    mover: Callable[[], Mover | None]  # the desk skill, looked up when needed (None: not running or no bridge)
    push: Callable[[str], Awaitable[None]]
    show_moves_desk: Callable[[], bool] = lambda: False  # the room show (#1719) moves the desk on this event
    clock: Callable[[], float] = time.monotonic
    _last_sent: dict[str, float] = field(default_factory=dict)
    _task: asyncio.Task | None = None
    _press: asyncio.Future | None = None  # the press itself, shielded: a stop never leaves it half logged

    def rise(self) -> asyncio.Task | None:
        return self._start("wake")

    def sleep(self) -> asyncio.Task | None:
        return self._start("sleep")

    def _start(self, which: Which) -> asyncio.Task | None:
        """Start the move in the background. None when nothing will be sent (off, no desk, in cooldown)."""
        if not self.settings.on(which) or self.mover() is None:
            return None
        if self._cooling(which):
            log.info("Desk on %s: inside the cooldown, nothing sent", which)
            return None
        if self.show_moves_desk():
            self._last_sent[which] = self.clock()  # the show moves it once; the clock starts for both
            log.info("Desk on %s: the room show moves it", which)
            return None
        if self._busy():
            log.info("Desk on %s: another move is still on its way, nothing sent", which)
            return None  # one move at a time: a second event while one is on its way sends nothing
        self._task = asyncio.create_task(self._move(which), name=f"arvex-desk-{which}")
        self._task.add_done_callback(_log_failure)
        return self._task

    def _busy(self) -> bool:
        return any(t is not None and not t.done() for t in (self._task, self._press))

    def _cooling(self, which: Which) -> bool:
        last = self._last_sent.get(which)
        return last is not None and self.clock() - last < self.settings.cooldown(which)

    async def _move(self, which: Which) -> None:
        mover = self.mover()
        if mover is None:
            return
        # Shielded: a stop that lands while the bridge is taking the press must not skip the log or the clock.
        self._press = asyncio.ensure_future(self._send(which, mover))
        self._press.add_done_callback(_log_failure)
        await asyncio.shield(self._press)

    async def _send(self, which: Which, mover: Mover) -> None:
        ok = await mover.press_preset(self.settings.preset(which), f"desk on {which}")
        if ok:
            self._last_sent[which] = self.clock()
        elif ok is False:  # no retry and no clock: whatever was in the way stays the owner's to clear
            await self._say(NO_MOVE)

    async def _say(self, text: str) -> None:
        try:
            await asyncio.wait_for(self.push(text), 3.0)
        except Exception as exc:
            log.warning("Desk on wake: could not say %r (%s)", text, type(exc).__name__)

    def cancel(self) -> None:
        """The kill switch or a stop: a move that has not started is dropped; one at the bridge finishes (and is
        logged), and the desk skill's own stop halts the desk."""
        if self._task is not None and not self._task.done():
            self._task.cancel()

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        press, self._press = self._press, None
        if press is not None and not press.done():  # the bridge call has its own timeout
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await press


def desk_auto_of(skills: object) -> DeskAuto | None:
    """The running mover, for the hooks in `sleep_say.py`; None when the skill isn't running."""
    for skill in skills or ():  # type: ignore[attr-defined]
        mover = getattr(skill, "mover", None)
        if getattr(skill, "name", "") == "desk_wake" and isinstance(mover, DeskAuto):
            return mover
    return None
