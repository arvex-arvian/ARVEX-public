"""Open ARVEX again after a crash, while the autopilot is on (#979).

Runs inside the always-on starter (arvex/starter.py). Every CHECK_SECONDS it asks: is ARVEX running? If
not, how did it end (data/lifeline.json, written by arvex/lifeline.py)? Only a run with real crash evidence
(CRASHED) that has been gone GONE_SECONDS is opened again. A quit, a shutdown, a kill from outside or a run
with no record never is: Dilshan closing ARVEX is always respected. At most one restart every RESTART_GAP
and MAX_PER_DAY a day; after that it stays off and sends one push, so a crash at start-up can't loop.

Turning the autopilot on (ARVEX_AUTOPILOT=1 in .env, read when the starter starts) is Dilshan saying he
expects these restarts. With it off, nothing restarts.

The down-watch (DownWatch, #1579) runs whether the autopilot is on or off. It never starts anything: when ARVEX
has been down DOWN_SECONDS and Dilshan didn't stop it himself (lifeline.stopped_by_owner), it sends one push for
that outage, at most MAX_PUSHES_PER_DAY a day.

ARVEX_KEEP_RUNNING=1 goes further (#1439): Dilshan wants ARVEX always there, so a closed window or a kill from
outside restarts it too, and each restart is pushed, as is a restart held back by RESTART_GAP (#2220: "restarting
at 14:20"). Only a stop he chose stays stopped: by voice ("shut down", also across a reboot; "stop the autopilot"
pauses this too), Ctrl+C when a console is open, Windows shutting down (until the PC starts again). The starter runs
ARVEX with no console, so there the real stops are voice, or ARVEX_KEEP_RUNNING=0 and ending the starter. Hidden mode
changes only the window: the wake word and the microphone still run only on this PC. Limits are the same, so a run
that keeps dying still ends in one push.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .lifeline import CLOSED, CRASHED, RUNNING

log = logging.getLogger(__name__)

CHECK_SECONDS = 30.0
GONE_SECONDS = 120.0
RESTART_GAP = timedelta(minutes=10)
MAX_PER_DAY = 3
GIVE_UP_TEXT = "ARVEX stopped 3 times today, so I've stopped restarting it. Start it yourself when you can."
RESTART_TEXT = "ARVEX stopped, so I started it again."
HELD_TEXT = "ARVEX stopped again soon after a restart, so I'll start it at {at}."

DOWN_SECONDS = 300.0
MAX_PUSHES_PER_DAY = 3
DOWN_TEXT = "ARVEX has been down for 5 minutes. Open ARVEX on your phone to start it."

# What decide() returns
WAIT, RESTART, GIVE_UP, PUSH, HELD = "wait", "restart", "give up", "push", "held"


@dataclass
class Lifeguard:
    clock: Callable[[], datetime] = datetime.now
    gone_since: datetime | None = None
    restarts: list[datetime] = field(default_factory=list)
    gave_up_on: str = ""  # the day the one push went out
    keep_running: bool = False  # ARVEX_KEEP_RUNNING: also restart after a closed window or an outside kill
    held_until: datetime | None = None  # the held-back restart already told (#2220), so it is said once

    def decide(self, running: bool, last_exit: str | None) -> str:
        """One check: WAIT, RESTART or GIVE_UP (said once a day). Pure, so it can be tested."""
        now = self.clock()
        if running:
            self.gone_since = None
            return WAIT
        # None is a record from before this boot, or none: after a reboot ARVEX should come back too.
        restart_on = (CRASHED, CLOSED, RUNNING, None) if self.keep_running else (CRASHED,)
        if last_exit not in restart_on:  # a stop he chose: left alone
            self.gone_since = None
            return WAIT
        if self.gone_since is None:
            self.gone_since = now
        if (now - self.gone_since).total_seconds() < GONE_SECONDS:
            return WAIT
        today = [t for t in self.restarts if t.date() == now.date()]
        if len(today) >= MAX_PER_DAY:
            if self.gave_up_on == now.date().isoformat():
                return WAIT
            self.gave_up_on = now.date().isoformat()
            return GIVE_UP
        if self.restarts and now - self.restarts[-1] < RESTART_GAP:
            until = self.restarts[-1] + RESTART_GAP
            if self.keep_running and self.held_until != until:  # keep-running tells every restart, and this wait
                self.held_until = until
                return HELD
            return WAIT
        self.restarts = today + [now]
        self.gone_since = None
        return RESTART


@dataclass
class DownWatch:
    """Tells Dilshan once when ARVEX has been down DOWN_SECONDS and he didn't stop it (#1579). Pure, like Lifeguard."""
    clock: Callable[[], datetime] = datetime.now
    down_since: datetime | None = None
    pushed_this_outage: bool = False  # cleared only when ARVEX is seen running again
    pushes: list[datetime] = field(default_factory=list)

    def decide(self, running: bool, by_owner: bool) -> str:
        """One check: WAIT, or PUSH once per outage and at most MAX_PUSHES_PER_DAY a day."""
        now = self.clock()
        if running:
            self.down_since = None
            self.pushed_this_outage = False
            return WAIT
        if by_owner:  # Dilshan stopped it: however long it stays down, that's what he wanted
            self.down_since = None
            return WAIT
        if self.down_since is None:
            self.down_since = now
        if self.pushed_this_outage or (now - self.down_since).total_seconds() < DOWN_SECONDS:
            return WAIT
        today = [t for t in self.pushes if t.date() == now.date()]
        if len(today) >= MAX_PUSHES_PER_DAY:
            self.pushes = today
            return WAIT
        self.pushes = today + [now]
        self.pushed_this_outage = True
        return PUSH


async def watch(guard: Lifeguard | None, is_running: Callable[[], Awaitable[bool]], last_exit: Callable[[], str | None],
                launch: Callable[[], None], push: Callable[[str], Awaitable[None]],
                interval: float = CHECK_SECONDS, down: DownWatch | None = None,
                by_owner: Callable[[], bool] = lambda: False) -> None:
    """The starter's background loop: the lifeguard (when the autopilot is on) and the down-watch (when given).
    One push per outage between them. One failed check never stops it."""
    while True:
        running = False
        try:
            running = await is_running()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the starter keeps running whatever one check does
            log.warning("The running check failed (%s)", type(exc).__name__)
        else:
            if guard is not None:
                await _lifeguard_step(guard, running, last_exit, launch, push, down)
            if down is not None:
                await _down_step(down, running, by_owner, push)
        await asyncio.sleep(interval)


async def _lifeguard_step(guard: Lifeguard, running: bool, last_exit: Callable[[], str | None],
                          launch: Callable[[], None], push: Callable[[str], Awaitable[None]],
                          down: DownWatch | None) -> None:
    try:
        last = await asyncio.to_thread(last_exit)
        action = guard.decide(running, last)
        if action == RESTART:
            log.warning("ARVEX has been gone for 2 minutes (%s); opening it again.", last)
            await asyncio.to_thread(launch)
            if guard.keep_running:
                await push(RESTART_TEXT)
        elif action == HELD and guard.held_until is not None:
            log.warning("ARVEX stopped again within %s of a restart; the next one waits.", RESTART_GAP)
            await push(HELD_TEXT.format(at=guard.held_until.strftime("%H:%M")))
        elif action == GIVE_UP:
            log.warning("ARVEX stopped %d times today; not restarting it again today.", MAX_PER_DAY)
            if down is not None and down.pushed_this_outage:
                return  # Dilshan already heard about this outage
            if down is not None:
                down.pushed_this_outage = True  # this push tells him; the down-watch doesn't send a second
            await push(GIVE_UP_TEXT)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the starter keeps running whatever one check does
        log.warning("The restart check failed (%s)", type(exc).__name__)


async def _down_step(down: DownWatch, running: bool, by_owner: Callable[[], bool],
                     push: Callable[[str], Awaitable[None]]) -> None:
    try:
        owner = False if running else await asyncio.to_thread(by_owner)
        if down.decide(running, owner) == PUSH:
            log.warning("ARVEX has been down for 5 minutes and wasn't stopped by Dilshan; sending one push.")
            await push(DOWN_TEXT)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the starter keeps running whatever one check does
        log.warning("The down check failed (%s)", type(exc).__name__)
