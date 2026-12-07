"""The page handling under `BrowserSession` (#893): attach, guard the site list, abort and close.

Moved out of `session.py` (#1736); the actions on the page are in `browser_session.py`.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .page import BrowserSite, BrowserUnavailable, Connect, PageLike
from .session_lines import ACTION_TIMEOUT_MS, NAV_TIMEOUT_MS, NO_WINDOW, NOTHING_OPEN, OFF_LIST, STOP_TIMEOUT

log = logging.getLogger("arvex.browser.session")  # the logger name from before the split


class SessionBase:
    """One tab in ARVEX's Chrome. `connect()` returns (context, page) and is the only way in."""

    def __init__(self, sites: dict[str, BrowserSite], connect: Connect,
                 action_timeout_ms: int = ACTION_TIMEOUT_MS, nav_timeout_ms: int = NAV_TIMEOUT_MS) -> None:
        self.sites = sites
        self.connect = connect
        self.action_timeout_ms = action_timeout_ms
        self.nav_timeout_ms = nav_timeout_ms
        self.context: Any = None
        self.page: PageLike | None = None
        self.site: BrowserSite | None = None  # the site last opened
        self.off_list = False  # a click left the list: no more actions until the next open
        self.last_shot: bytes | None = None  # kept for the face and phone panel later
        self.busy = False
        self.progress = (0, 0)  # fields done of total, for "stopped after 3 of 6"
        self.interrupted: tuple[int, int] | None = None  # progress when a fill was cancelled
        self._abort = False

    @property
    def connected(self) -> bool:
        return self.page is not None and not self._closed(self.page)

    @staticmethod
    def _closed(page: PageLike) -> bool:
        try:
            return bool(page.is_closed())
        except Exception:
            return True

    async def _page(self) -> PageLike:
        """The page, attaching (or starting Chrome) the first time and once more if the window was closed."""
        if self.page is not None and not self._closed(self.page):
            return self.page
        self.page = None
        try:
            self.context, self.page = await self.connect()
        except BrowserUnavailable:
            raise
        except Exception as exc:
            log.warning("ARVEX's browser didn't start (%s)", type(exc).__name__)
            raise BrowserUnavailable(NO_WINDOW) from exc
        return self.page

    def _guard(self, page: PageLike) -> BrowserSite:
        """The site the page is on, if it may be used. Raises with the line to say otherwise."""
        if self.off_list:
            raise BrowserUnavailable(OFF_LIST)
        if self.site is None:
            raise BrowserUnavailable(NOTHING_OPEN)
        if not self.site.owns(page.url):
            self.off_list = True
            log.info("ARVEX's browser left the allowed sites; actions refused until the next open")
            raise BrowserUnavailable(OFF_LIST)
        return self.site

    def abort(self) -> tuple[int, int] | None:
        """Stop at once; Chrome stays open. Returns (done, total) if a fill was running or was cut off."""
        was = self.progress if self.busy else self.interrupted
        self._abort = True
        self.interrupted = None
        page = self.page
        if page is not None and not self._closed(page):
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None:
                task = loop.create_task(asyncio.wait_for(page.evaluate("() => window.stop()"), STOP_TIMEOUT))
                task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return was

    async def close(self) -> None:
        """Disconnect only: Chrome stays open so a filled form waits for Dilshan."""
        self.page = None
        self.context = None
