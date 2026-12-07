"""The dark start of the wake show, on the follower: this PC's route screens go black while the leader lowers the desk
with the lights off, as in game mode but without turning game mode on.

`ShowDark` drives its own warm black-screen helper (`BlackScreens`, #1944) on every route screen this PC has. The
black always comes down by itself: after `max_ms` at the latest (a sleep has no limit: until a key or click on this
PC), on `lift` (the sand starts, the leader ends the
dark or stops the show) and on `close`. Nothing here touches the lights or the desk.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from ..monitors import list_monitors
from ..window_front import used_since
from . import _start_black
from ._mode_screens import black_rects
from ._sand_route import HOSTS, ROUTE_FILE, MonitorLike, Rect, load_route

log = logging.getLogger("arvex.room_show")

MIN_DARK_MS, MAX_DARK_MS = 1000, 90_000  # a dark outside this is refused: the desk lowers for at most 30 s

USE_POLL_S = 0.2
USE_GRACE_S = 1.5  # the key or click that asked for the sleep doesn't end it


def route_rects(route_file: Path = ROUTE_FILE, host: str = "",
                monitors: Callable[[], Sequence[MonitorLike]] = list_monitors) -> list[Rect]:
    """Every route screen of this PC (game mode keeps one; the wake keeps none)."""
    return list(black_rects(load_route(route_file), host if host in HOSTS else "", monitors(), ()).values())


class ShowDark:
    def __init__(self, black: Any, rects: Callable[[], list[Rect]],
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
                 hold: Callable[[bool], None] = lambda on: None) -> None:
        self._hold = hold  # ARVEX's own side screens go black too, so nothing flashes as this black lifts (#2010)
        self.black, self._rects, self._sleep = black, rects, sleep
        self._task: asyncio.Task | None = None  # shows the black, then waits out its longest time
        self._lifting: asyncio.Task | None = None  # kept so a cancelled lift still hides
        self._lock = asyncio.Lock()  # one show or hide at a time

    @property
    def on(self) -> bool:
        return self._task is not None and not self._task.done()

    async def warm(self) -> None:
        if self.black.available:
            await self.black.warm()

    def start(self, max_ms: int | None, fade_ms: int = 0) -> None:
        """Black, slowly with `fade_ms`, for at most `max_ms` (None: a sleep, until a key or click here). Replaces one
        still up."""
        old, self._task = self._task, None
        if old is not None:
            old.cancel()
        seconds = None if max_ms is None else max_ms / 1000
        self._task = asyncio.create_task(self._run(seconds, old, fade_ms), name="arvex-room-show-dark")
        self._task.add_done_callback(_log_failure)

    async def lift(self) -> None:
        """The black comes down; does nothing when no dark is up. Being cancelled never leaves a screen black: the
        hide runs on as its own task."""
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        self._lifting = asyncio.create_task(self._finish(task), name="arvex-room-show-undark")
        self._lifting.add_done_callback(_log_failure)
        await asyncio.shield(self._lifting)

    async def _finish(self, task: asyncio.Task) -> None:
        await asyncio.wait({task})  # a show still in flight has ended before the hide is sent
        if self._task is None:  # else a newer dark already took the windows over
            await self._hide()

    async def close(self) -> None:
        try:
            await self.lift()
        finally:
            await self.black.close()  # its windows go with it

    async def _run(self, seconds: float | None, old: asyncio.Task | None, fade_ms: int) -> None:
        if old is not None:
            await asyncio.wait({old})
        try:
            rects = await asyncio.to_thread(self._rects)
            if not rects:
                log.info("Room show: no route screen here to black out")
                if old is not None:
                    await self._hide()  # a black it replaced never stays up
                return
            async with self._lock:
                shown = await (self.black.show(rects, fade_ms) if fade_ms else self.black.show(rects))
            if shown == len(rects):  # this black covers everything: the one from the click may go, unseen
                await asyncio.to_thread(_start_black.clear)
            log.info("Room show: dark start, %d of %d screens black", shown, len(rects))
            if seconds is None:
                await self._until_used(fade_ms / 1000)
            else:
                self._hold(True)
                await self._sleep(seconds)
                log.warning("Room show: the dark start ran out of time, so the screens come back")
        except asyncio.CancelledError:
            raise  # lift() hides, or a newer dark takes the windows over
        except Exception:
            await self._hide()
            raise
        await self._hide()

    async def _until_used(self, fade: float) -> None:
        await self._sleep(USE_GRACE_S)
        used_since(float("inf"))  # what was pressed before now doesn't count
        began = time.monotonic()
        while not used_since(began):
            if time.monotonic() - began >= fade:
                self._hold(True)  # only once the slow fade is over, under the black
            await self._sleep(USE_POLL_S)
        log.info("Room show: a key or click here ended the sleep")

    async def _hide(self) -> None:
        self._hold(False)
        async with self._lock:
            if not await self.black.hide():
                log.warning("Room show: the black-screen helper didn't answer, so it was ended")


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Room show: the dark start failed here (%s)", type(task.exception()).__name__)
