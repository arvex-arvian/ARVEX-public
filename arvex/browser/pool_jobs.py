"""The pool's background fills, stopping and one-at-a-time click questions (#1035).

Moved out of `pool.py` (#1736). `BrowserPool` (`browser_pool.py`) builds on `PoolJobs` and sets the attributes
it names. `confirm` reads `CONFIRM_WAIT` from `pool.py` at call time, so patch it there.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .page import BrowserUnavailable
from .pool_lines import (
    BUSY_STATES,
    CLOSED,
    DONE,
    FAILED,
    FILL_STARTED,
    FILLING,
    FINISH_BLANK,
    FINISH_DONE,
    FINISH_FAILED,
    JOB_PREFIX,
    MAX_WINDOWS,
    NO_BACKGROUND,
    READY,
    STILL_FILLING,
    STOP_ALL_THREE,
    STOP_BOTH,
    STOP_ONE,
    STOP_ONE_AFTER,
    STOPPED,
    WAITING_YES,
    number_word,
)
from .window import BrowserWindow

log = logging.getLogger("arvex.browser.pool")  # the logger name from before the split


class PoolJobs:
    """Filling, stopping and asking for `BrowserPool`."""

    say: Callable[[str], Awaitable[bool]] | None
    start_job: Callable[[str, Callable[[], Awaitable[object]]], str] | None
    live: Callable[[], list[BrowserWindow]]
    _ask_lock: asyncio.Lock
    _buttons: dict[str, str]

    # Filling

    def start_fill(self, window: BrowserWindow, items: list[tuple[str, str]]) -> str:
        """Fill in the background and return the line to say now. The finish line comes when it's done."""
        if window.state in BUSY_STATES:
            raise BrowserUnavailable(STILL_FILLING.format(site=window.name))

        async def work() -> None:
            await self._fill(window, items)

        before = window.state
        window.state = FILLING
        window.last_report = None
        window.session.progress = (0, len(items))
        try:
            if self.start_job is not None:
                self.start_job(JOB_PREFIX + f"filling {window.name}", work)
            else:
                window.fill = asyncio.create_task(work(), name="arvex-browser-" + window.key)
                window.fill.add_done_callback(lambda t: t.cancelled() or t.exception())
        except Exception as exc:  # the job list is full, or the kill switch is on
            log.info("Couldn't start a background fill (%s)", type(exc).__name__)
            window.state = before
            raise BrowserUnavailable(NO_BACKGROUND) from exc
        return FILL_STARTED.format(total=len(items), site=window.name)

    async def _fill(self, window: BrowserWindow, items: list[tuple[str, str]]) -> None:
        finish = ""
        try:
            report = await window.session.fill(items)
        except asyncio.CancelledError:
            window.state = STOPPED
            raise
        except BrowserUnavailable as exc:
            log.info("Background fill on %s stopped: %s", window.key, exc.line)
            window.state = CLOSED if window.session.page is None else FAILED
            finish = FINISH_FAILED.format(site=window.name)
        except Exception as exc:  # a fill that breaks never takes ARVEX with it
            log.warning("Background fill on %s failed (%s)", window.key, type(exc).__name__)
            window.state = FAILED
            finish = FINISH_FAILED.format(site=window.name)
        else:
            window.last_report = report
            if report.stopped:
                window.state = STOPPED
            else:
                window.state = DONE
                left = len(report.not_found) + len(report.skipped)
                finish = (FINISH_BLANK.format(site=window.name, n=number_word(left)) if left
                          else FINISH_DONE.format(site=window.name))
        if finish and self.say is not None:
            try:
                await self.say(finish)  # False = ARVEX was busy; "what are you working on" says it later
            except Exception as exc:
                log.warning("Couldn't say a browser finish line (%s)", type(exc).__name__)

    # Stopping

    def abort(self, key: str | None = None) -> list[tuple[BrowserWindow, tuple[int, int] | None]]:
        """Stop one window (by key) or all of them. Chrome stays open; at three windows a stopped one is where
        the next site goes. An idle or finished window only becomes spare when it is named on its own: a bare
        "stop" stops the busy ones, so a filled form waiting for Dilshan is never handed to the next site.
        Returns each window with (done, total) if a fill was running or was cut off."""
        targets = self.live() if key is None else [w for w in self.live() if w.key == key]
        stopped = []
        for w in targets:
            was = w.session.abort()
            if w.state in BUSY_STATES or (key is not None and w.state in (READY, DONE)):
                w.state = STOPPED
            stopped.append((w, was))
        return stopped

    def stop_line(self, stopped: list[tuple[BrowserWindow, tuple[int, int] | None]], one: bool) -> str:
        """What ARVEX says after `abort`."""
        if one and stopped:
            w, was = stopped[0]
            if was and was[0]:
                return STOP_ONE_AFTER.format(site=w.name, done=number_word(was[0]), total=number_word(was[1]))
            return STOP_ONE.format(site=w.name)
        return STOP_ALL_THREE if len(stopped) >= MAX_WINDOWS else STOP_BOTH

    # Asking

    async def confirm(self, window: BrowserWindow, button: str, ask: Callable[[], Awaitable[bool]]) -> bool | None:
        """Run `ask` (the spoken yes/no) once no other window is asking. None: nobody answered the line in
        `CONFIRM_WAIT` seconds, so the button wasn't pressed. Questions go one at a time, first come first."""
        from . import pool  # read the limit there at call time, so a patch on `pool` still applies

        try:
            await asyncio.wait_for(self._ask_lock.acquire(), pool.CONFIRM_WAIT)
        except asyncio.TimeoutError:
            return None
        before = window.state
        window.state = WAITING_YES
        self._buttons[window.key] = button
        try:
            return bool(await ask())
        finally:
            self._buttons.pop(window.key, None)
            if window.state == WAITING_YES:
                window.state = before
            self._ask_lock.release()
