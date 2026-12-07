"""The room show (#1719): when ARVEX starts or wakes, the sand flows across every screen and the lights sweep; when
it sleeps, the screens fade to black and the desk goes down. `RoomShow` is the only coordinator. It runs in the
background, so start-up, waking and listening never wait for it, and every part (screens, lights, desk) can fail alone.

The screens, lights and desk are small Protocols so tests use fakes. The screens are `SandScreens`
(`_show_screens.py`, an overlay child process), or `NoScreens` where it can't play. The desk part (`ShowDesk`,
`_show_desk.py`) runs as its own task next to the show, so a new show or a stop cancels it alone, and only when
`ARVEX_SHOW_DESK` is on and the hook allows it. On the follower laptop (`follows`, part C2) it starts nothing of
its own: the leader's signed shows play there through `ShowFollower` (`_show_roles.py`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Literal

from ._show_dark_lead import DarkWake
from ._show_ports import PEER_TIMEOUT, DeskPart, Lights, NoDesk, NoScreens, ScreenRunner, Which  # noqa: F401
from ._show_start_later import StartLater
from ._show_steps import STEP_TIMEOUT, ShowSettings, ask_peer, try_step
from ._show_tasks import log_failure as _log_failure
from ._show_tasks import logged as _logged

log = logging.getLogger("arvex.room_show")

SLEEP_TIMEOUT = 10.0  # the other PC is asked a few times (`SLEEP_TRIES`)
START_IN_MS = 2500  # both PCs start together; at 500 the busy follower missed the start (24 Nov)


class RoomShow(StartLater):
    def __init__(self, screens: ScreenRunner, lights: Lights, desk: DeskPart, settings: ShowSettings,
                 push: Callable[[str], Awaitable[None]], cue: Callable[[float], Awaitable[None]] | None = None) -> None:
        self.screens, self.lights, self.desk, self.settings, self._push = screens, lights, desk, settings, push
        self._cue = cue  # on waking: tell the face when the sand reaches it, so it forms as the sand arrives
        self.hold: Callable[[bool], None] = lambda on: None  # the side screens stay black until the sand (#2010)
        self._task: asyncio.Task | None = None
        self._desk_task: asyncio.Task | None = None
        self.began = asyncio.Event()  # the sand has begun (the opening music waits for it)
        self.follows = False  # ARVEX_SHOW_ROLE=follower: only the leader's signed shows play here (part C2)
        self.dark: DarkWake | None = None  # the dark start (#1996): only for a wake that moves the desk
        self.mode_active: Callable[[], bool] = lambda: False  # game mode on (#1944): lights only, no sand or desk

    @property
    def replaces_side_screens(self) -> bool:
        """True when the show plays the sand itself, so the old side-screen sweep must not play twice."""
        return self.settings.scenes and self.screens.available

    def wake(self, why: Literal["start", "wake"], desk: bool = True) -> asyncio.Task | None:
        """Start the wake show in the background. None when the show is off. With `desk` False the desk stays put
        (a phone ask, a stop, a restart nobody may be at the PC for) and a desk move still running is left alone."""
        return self._start("wake", why, desk)

    def sleep(self, desk: bool = True) -> asyncio.Task | None:
        return self._start("sleep", "sleep", desk)

    async def stop_desk(self) -> bool | None:
        """Cancel the show's desk move, then /stop if the desk may be moving. None when nothing was moving, else
        whether the bridge took the stop."""
        self.no_start_desk()
        task, self._desk_task = self._desk_task, None
        moving = self.desk.busy()  # read before the cancel: halt() must know a press was in flight
        if task is not None and not task.done():
            task.cancel()
            moving = True
        return await self.desk.halt() if moving else None

    def cancel_desk(self) -> None:
        """A desk command by voice takes over: the show sends no more presses (no /stop, the command moves it)."""
        self.no_start_desk()
        if self._desk_task is not None:
            self._desk_task.cancel()

    async def stop(self) -> None:
        """Stop the desk first, then end the show, wait for it to wind down and close the sand's windows."""
        await self.stop_desk()
        self.cancel_start()
        task, self._task = self._task, None
        self.hold(False)
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        await self.stop_screens()

    async def stop_screens(self) -> bool:
        """End the sand now. True if it was playing."""
        busy = self.screens.busy()
        try:
            await asyncio.wait_for(self.screens.stop(), STEP_TIMEOUT)
        except Exception as exc:
            log.warning("Room show: stopping the screens failed (%s)", type(exc).__name__)
        return busy

    def _start(self, show: Which, why: str, desk: bool) -> asyncio.Task | None:
        self.cancel_start()  # a newer show (a sleep said while the windows open) replaces a start still waiting
        if not self.settings.scenes:
            return None
        if self.follows:  # no sand, lights or desk of its own; the waking face forms now unless a leader show plays
            return None if why != "wake" or self.screens.busy() else _logged(self._face(0.0), "cue")
        if self._task is not None and not self._task.done():
            self._task.cancel()  # a new show replaces one still playing
        self.hold(show == "wake" and self.replaces_side_screens and not self.mode_active())
        moves = desk and self.settings.desk and not self.mode_active()
        bottom = asyncio.Event() if moves and show == "wake" and self.dark is not None else None
        self._task = asyncio.create_task(self._run(show, why, bottom), name=f"arvex-room-show-{show}")
        self._task.add_done_callback(_log_failure)
        if moves:
            old = self._desk_task
            if old is not None and not old.done():
                old.cancel()  # one desk move at a time: this show's replaces the old one
            self._desk_task = _logged(self._move_desk(show, old, bottom), f"desk-{show}")
            if bottom is not None:  # a move that ends, fails or is stopped early never keeps the show dark
                self._desk_task.add_done_callback(lambda _: bottom.set())
        elif self.settings.desk:
            log.info("Room show: the desk stays put this %s (a phone ask, a stop, a restart or game mode)", why)
        return self._task

    async def _move_desk(self, show: Which, old: asyncio.Task | None, bottom: asyncio.Event | None) -> None:
        if old is not None:
            await asyncio.wait({old})  # the old move has let go before this one presses
        if bottom is not None and self.dark is not None:
            await self.dark.peer_ready()  # lower only once the other PC's windows are up, so the rise meets the sand
        await (self.desk.move(show) if bottom is None else self.desk.move(show, bottom.set))

    async def _run(self, show: Which, why: str, bottom: asyncio.Event | None = None) -> None:
        log.info("Room show: %s (%s)", show, why)
        if bottom is not None and self.dark is not None:
            await self.dark.until(bottom)
            if not self._current():
                return  # the newer show holds the screens now, or stop() let them go
        lights = asyncio.create_task(try_step(lambda: self.lights.scene(show), f"the {show} lights failed"))
        try:
            await (self._sleep_screens() if show == "sleep" else self._screens(show, why))
        finally:
            if self._current():
                self.hold(False)  # also when no sand came: the screens never stay black
            asyncio.get_running_loop().call_later(START_IN_MS / 1000, self.began.set)  # as the sand starts
            if not self._current():
                lights.cancel()  # a newer show or "off" replaces this one: its scene must not finish after (#1719)
            await asyncio.gather(lights, return_exceptions=True)  # a failed scene is logged in _lights

    def _current(self) -> bool:
        """False once a newer show or stop() took over. Checked as well as cancel(): before 3.12, wait_for can drop
        a cancel that lands just as its step finishes, and the replaced show would then play on."""
        return self._task is asyncio.current_task()

    async def _sleep_screens(self) -> None:
        """No sand on sleep (Dilshan, 24 Nov): this PC's screens dim with the face, the other PC's go black."""
        peer = getattr(self.screens, "sleep", None)
        try:
            await self.screens.stop()  # a wake's sand still playing
            if peer is not None and not self.mode_active():
                await asyncio.wait_for(peer(), SLEEP_TIMEOUT)
        except Exception as exc:
            log.warning("Room show: the sleep screens failed (%s)", type(exc).__name__)

    async def _screens(self, show: Which, why: str) -> None:
        if self.mode_active():  # game mode's black windows are up: no sand, and the follower isn't asked (#1944)
            log.info("Room show: game mode is on, so only the lights play")
            await try_step(self.screens.stop, "waking the other screens failed")  # else they stay asleep
            if why in ("wake", "start"):
                await self._face(0.0)
            return
        if not self.screens.available:
            log.info("Room show: no screen runner on this PC, so only the lights play")
            return
        check = await ask_peer(self.screens)
        if not self._current():
            return
        if not check.ok and check.push:
            await try_step(lambda: self._push(check.reason), f"could not push {check.reason!r}")
        if not check.ok:
            log.info("Room show: playing solo (%s)", check.reason)
        face_in = 0.0
        try:
            face_in = await asyncio.wait_for(self.screens.play(show, START_IN_MS, not check.ok), STEP_TIMEOUT)
        except Exception as exc:
            log.warning("Room show: the screens failed (%s)", type(exc).__name__)
        if why in ("wake", "start") and self._current():
            await self._face(face_in)

    async def _face(self, seconds: float) -> None:
        """The waking or starting face waits for this: 0.0 means "form now". Not told, it forms after its own wait."""
        if self._cue is not None:
            await try_step(lambda: self._cue(seconds), "could not cue the face")


def room_show_of(skills: object) -> RoomShow | None:
    """The running room show, for the start-up, wake and sleep hooks; None when the skill isn't running."""
    shows = (getattr(s, "show", None) for s in skills or () if getattr(s, "name", "") == "room_show")  # type: ignore
    return next((show for show in shows if isinstance(show, RoomShow)), None)
