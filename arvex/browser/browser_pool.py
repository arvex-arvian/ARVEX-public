"""`BrowserPool`: up to three windows of ARVEX's own Chrome, one `BrowserSession` each (#1035).

One Chrome, one CDP connection, one window per site. Window one is the session ARVEX has always had, so
the single-window flow is unchanged; windows two and three open in the background (`PlaywrightConnector.new_window`),
each on the next screen of the browser screen list and never on the face's screen. Nothing here presses a key,
moves the mouse or changes which window is in front. Safety is per window, because each window has its own
session: the site list, the off-list guard and the read-back all run on that window's page.

Moved out of `pool.py` (#1736): looking and opening are here, filling, stopping and asking in `pool_jobs.py`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from .browser_session import BrowserSession
from .label import label_text, set_label
from .page import BrowserSite, BrowserUnavailable
from .pool_jobs import PoolJobs
from .pool_lines import (
    ALREADY_OPEN,
    ALREADY_OPEN_HERE,
    BUSY_STATES,
    CLOSED,
    CLOSED_BY_HAND,
    COUNT,
    FAILED,
    MAX_WINDOWS,
    OPENING,
    READY,
    STILL_FILLING,
    STOPPED,
)
from .window import BrowserWindow, PoolFull, Position


class BrowserPool(PoolJobs):
    """The windows, the screen each opens on, the background fills and the one-at-a-time click questions.

    `screens()` is the browser screen list, `face()` the face's screen (never used), `spot(n)` the top-left of
    screen n. `say(line)` speaks a finish line when ARVEX is idle and says whether it did. `start_job` is
    `JobManager.start_task`, so the kill switch cancels background fills; without it the pool runs its own tasks.
    """

    def __init__(self, sites: dict[str, BrowserSite], connector: Any = None,
                 spot: Callable[[int], Position | None] = lambda n: None, primary: BrowserSession | None = None,
                 screens: Callable[[], list[int]] = lambda: [], face: Callable[[], int | None] = lambda: None,
                 say: Callable[[str], Awaitable[bool]] | None = None,
                 start_job: Callable[[str, Callable[[], Awaitable[object]]], str] | None = None) -> None:
        self.sites = sites
        self.connector = connector
        self.spot = spot
        self.primary = primary if primary is not None else BrowserSession(sites, connector)
        self.screens = screens
        self.face = face
        self.say = say
        self.start_job = start_job
        self.windows: dict[str, BrowserWindow] = {}
        self._open_lock = asyncio.Lock()
        self._ask_lock = asyncio.Lock()
        self._buttons: dict[str, str] = {}  # window key -> the button a question is open for

    # Looking

    def live(self) -> list[BrowserWindow]:
        """Windows still open, in the order they opened. A window Dilshan closed is marked and left out."""
        for w in self.windows.values():
            page = w.session.page
            if w.state != CLOSED and page is not None and w.session._closed(page):
                w.state = CLOSED
        return [w for w in self.windows.values() if w.state != CLOSED]

    def get(self, key: str | None = None) -> BrowserWindow | None:
        """The window for a site key; with no key, the only live window (None if there are none or several)."""
        live = self.live()
        if key is None:
            return live[0] if len(live) == 1 else None
        return next((w for w in live if w.key == key), None)

    def busy(self) -> bool:
        return any(w.state in BUSY_STATES for w in self.live())

    def screen_list(self) -> list[int]:
        """The browser screens without the face's, in order."""
        face = self.face()
        return [n for n in dict.fromkeys(self.screens()) if n != face]

    def screen_for(self, index: int) -> int | None:
        """Window `index` (counting from 0) goes to screens[min(index, last)]; None if no list is set."""
        listed = self.screen_list()
        return listed[min(index, len(listed) - 1)] if listed else None

    def status_lines(self) -> list[str]:
        return [w.clause(self._buttons.get(w.key, "")) for w in self.windows.values()]

    def status(self) -> str:
        """The spoken answer to "what are you working on", windows only. Closed windows are said once."""
        lines = self.status_lines()
        if not lines:
            return ""
        text = COUNT[min(len(lines), MAX_WINDOWS)] + " " + " ".join(lines)
        for key in [k for k, w in self.windows.items() if w.state == CLOSED]:
            del self.windows[key]
        return text

    # Opening

    def _wants_parallel(self, live: list[BrowserWindow]) -> bool:
        """A different site gets a window of its own when work is already split up; else the one window navigates."""
        return len(live) >= 2 or any(w.task or w.state in BUSY_STATES for w in live)

    async def open(self, key: str, task: str | None = None) -> BrowserWindow:
        """Open `key` in a window and return it; `window.line` is what to say. Raises `PoolFull` at three windows
        when none of them was stopped."""
        site = self.sites.get(key)
        if site is None:
            raise BrowserUnavailable("I don't know that site yet.")
        async with self._open_lock:  # two opens at once must not both take the last slot
            live = self.live()
            same = next((w for w in live if w.key == key), None)
            if same is not None:
                where = f" on screen {same.screen}" if same.screen else ""
                same.line = (ALREADY_OPEN.format(site=site.name, screen=same.screen) if where
                             else ALREADY_OPEN_HERE.format(site=site.name))
                return same
            if live and self._wants_parallel(live) and getattr(self.connector, "new_window", None) is not None:
                if len(live) < MAX_WINDOWS:
                    return await self._open_new(site, task, len(live))
                # At the cap the oldest window Dilshan stopped (or that broke) goes to the new site. A filled
                # form waiting for him is never navigated away from.
                spare = next((w for w in live if w.state in (STOPPED, FAILED) and not w.session.busy), None)
                if spare is None:
                    raise PoolFull([w.name for w in live])
                self._move(spare, site, task)
                return await self._navigate(spare, label=True)
            if live:  # legacy: one window, no parallel work yet, so it goes to the new site
                window = live[0]
                if window.state in BUSY_STATES:
                    raise BrowserUnavailable(STILL_FILLING.format(site=window.name))
                self._move(window, site, task)
            else:
                window = BrowserWindow(key, site, self.primary, self.screen_for(0), task)
                self.windows.clear()  # nothing live: whatever is left was closed by hand
                self.windows[key] = window
            return await self._navigate(window, label=task is not None)

    def _move(self, window: BrowserWindow, site: BrowserSite, task: str | None) -> None:
        """Hand an open window to another site. It keeps its session and its screen."""
        del self.windows[window.key]
        window.key, window.site, window.task, window.state = site.key, site, task, OPENING
        window.last_report = None
        self.windows[site.key] = window

    async def _open_new(self, site: BrowserSite, task: str | None, index: int) -> BrowserWindow:
        screen = self.screen_for(index)
        position = self.spot(screen) if screen else None
        label = label_text(task, site.name)
        used: list[int] = []
        connector = self.connector

        async def connect() -> tuple[Any, Any]:
            if used:  # Dilshan closed it: never reopen quietly
                raise BrowserUnavailable(CLOSED_BY_HAND.format(site=site.name))
            used.append(1)
            return await connector.new_window(position, label)

        primary = self.primary
        session = BrowserSession(self.sites, connect, primary.action_timeout_ms, primary.nav_timeout_ms)
        window = BrowserWindow(site.key, site, session, screen, task)
        self.windows[site.key] = window
        return await self._navigate(window, label=False)  # new_window already labelled it

    async def _navigate(self, window: BrowserWindow, label: bool) -> BrowserWindow:
        try:
            window.line = await window.session.open(window.key)
        except BaseException:
            self.windows.pop(window.key, None)  # a window that never opened isn't one of the three
            raise
        window.state = READY
        if label and window.session.page is not None:
            await set_label(window.session.page, label_text(window.task, window.name))
        return window
