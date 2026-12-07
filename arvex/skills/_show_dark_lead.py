"""The leader's dark start of the wake show (#1996, Dilshan 24 Nov): like game mode, every screen goes
black and the lights go off while the desk goes all the way down; only then does the show start and the desk rise.

`DarkStage` is one PC's black windows (game mode's helper child, its own copy, no game mode state). It clears itself
after `MAX_DARK` seconds, so a lost message or the other laptop dying never leaves a PC black. `DarkWake` is the
leader's part: both PCs dark, wait for the desk, then both clear. No desk move (a phone wake): no dark.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence

from ..monitors import list_monitors
from . import _predark
from ._mode_screens import BlackScreens, black_rects
from ._sand_route import MonitorLike
from ._show_tasks import logged

log = logging.getLogger("arvex.room_show")

MAX_DARK = 60.0  # the lowering runs about 33 s; a PC never stays black longer than this
STEP_TIMEOUT = 3.0
READY_WAIT = 15.0  # PRIVATE took about 14 s to get its windows up on 24 Nov


class DarkStage:
    def __init__(self, cfg: dict | None, host: str, black: BlackScreens | None = None,
                 monitors: Callable[[], Sequence[MonitorLike]] = list_monitors, max_dark: float = MAX_DARK) -> None:
        self._cfg, self._host, self._monitors, self._max = cfg, host, monitors, max_dark
        self.black = black or BlackScreens()
        self._timer: asyncio.Task | None = None
        self._want = False  # off() while on() is still starting wins: the screens never go black after it

    def warm_soon(self) -> None:
        """Start the helper now, so the first dark doesn't wait for it."""
        with contextlib.suppress(RuntimeError):  # no event loop at set-up: it starts with the first show
            logged(self.black.warm(), "dark-warm")

    async def on(self) -> None:
        self._want = True
        rects = black_rects(self._cfg, self._host, await asyncio.to_thread(self._monitors), ())
        if not rects or not self._want:
            return
        self._cancel()
        self._timer = logged(self._clear_later(), "dark-limit")
        up = await self.black.show(list(rects.values()))
        if not self._want:
            await self.black.hide()
            return
        log.info("Room show: dark, %d of %d screens black", up, len(rects))

    async def off(self) -> None:
        self._want = False
        self._cancel()
        await self.black.hide()

    async def close(self) -> None:
        self._want = False
        self._cancel()
        await self.black.close()

    async def _clear_later(self) -> None:
        await asyncio.sleep(self._max)
        self._timer, self._want = None, False
        log.warning("Room show: still dark after %.0f s, clearing the screens", self._max)
        await self.black.hide()

    def _cancel(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()


class DarkWake:
    def __init__(self, stage: DarkStage, peer: Callable[[bool], Awaitable[None]] | None,
                 lights_off: Callable[[], Awaitable[None]], limit: float = MAX_DARK - 5,
                 ready: Callable[[], Awaitable[bool]] | None = None, ready_wait: float = READY_WAIT,
                 poll: float = 1.0) -> None:
        self.stage, self._peer, self._lights_off, self._limit = stage, peer, lights_off, limit
        self._ready, self._ready_wait, self._poll = ready, ready_wait, poll
        self._is_dark = asyncio.Event()  # both PCs were told: a hello before that would spoil the dark's own hello

    async def until(self, bottom: asyncio.Event) -> None:
        """Dark on both PCs until the desk is down (or its move ended, or the limit); always cleared again."""
        try:
            self._is_dark.clear()
            await asyncio.gather(*(self._step(c) for c in (self.stage.on(), self._tell(True), self._lights_off())))
            self._is_dark.set()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(bottom.wait(), self._limit)
        finally:
            clearing = logged(self._clear(), "dark-clear")  # its own task: a cancelled show still clears both PCs
        await asyncio.shield(clearing)

    async def peer_ready(self) -> None:
        """Wait, while dark, until the other PC says its windows are up; at most `ready_wait` s, never failing."""
        if self._ready is None:
            return
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._wait_ready(), self._ready_wait)

    async def _wait_ready(self) -> None:
        await self._is_dark.wait()
        while not await self._ready():  # type: ignore[misc]
            await asyncio.sleep(self._poll)

    async def close(self) -> None:
        """ARVEX is closing: both PCs clear, and this PC's helper ends."""
        await asyncio.gather(self._step(self.stage.close()), self._step(self._tell(False)))

    async def _clear(self) -> None:
        _predark.release()  # the black from the click goes with it
        await asyncio.gather(self._step(self.stage.off()), self._step(self._tell(False)))

    async def _tell(self, on: bool) -> None:
        if self._peer is not None:
            await self._peer(on)

    async def _step(self, coro: Awaitable[None]) -> None:
        try:
            await asyncio.wait_for(coro, STEP_TIMEOUT)
        except Exception as exc:  # each part can fail alone, as in the rest of the show
            log.warning("Room show: a dark step failed (%s)", type(exc).__name__)


def dark_wake(screens: object, lights_off: Callable[[], Awaitable[None]]) -> DarkWake | None:
    """The leader's dark start on the two joined PCs; None for a solo PC, which wakes as before."""
    local, peer = getattr(screens, "local", None), getattr(screens, "dark", None)
    if local is None or peer is None:
        return None
    stage = DarkStage(local.cfg, local.host)
    stage.warm_soon()
    return DarkWake(stage, peer, lights_off, ready=getattr(screens, "follower_ready", None))
