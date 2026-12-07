"""`PlaywrightConnector`: attach to ARVEX's Chrome over CDP and open background windows (#893, #1035).

Moved out of `session.py` (#1736). Playwright is imported lazily here, so ARVEX runs without it.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from .chrome import Chrome, ChromeMissing, forget_port
from .label import set_label
from .page import BrowserUnavailable, PageLike
from .session_lines import NO_CHROME, NO_PLAYWRIGHT, NO_WINDOW

log = logging.getLogger("arvex.browser.session")  # the logger name from before the split


class PlaywrightConnector:
    """Attach to ARVEX's Chrome over CDP, starting it first if it isn't running."""

    def __init__(self, chrome: Chrome) -> None:
        self.chrome = chrome
        self._pw: Any = None
        self._browser: Any = None

    async def __call__(self) -> tuple[Any, PageLike]:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise BrowserUnavailable(NO_PLAYWRIGHT) from exc
        if self._pw is None:
            self._pw = await async_playwright().start()
        port = self.chrome.known_port()
        browser = None
        if port is not None:
            try:
                browser = await self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=3000)
            except Exception:
                forget_port(self.chrome.profile_dir)  # left by a Chrome that was closed
        if browser is None:
            try:
                port = await self.chrome.start_new()
            except ChromeMissing as exc:
                raise BrowserUnavailable(NO_CHROME) from exc
            browser = await self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=5000)
        self._browser = browser
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = context.pages[0] if context.pages else await context.new_page()
        return context, page

    async def new_window(self, position: tuple[int, int] | None, label: str) -> tuple[Any, PageLike]:
        """Open one more window of this Chrome in the background and return (context, page) (#1035).

        Only three DevTools calls are made: `Target.createTarget` (new window, background, so it isn't brought
        forward), then `Browser.getWindowForTarget` and `Browser.setWindowBounds` to put it on its screen. No
        key, no mouse, no foreground call. The page is found by a tag in its URL.
        """
        from . import session  # read the limit there at call time, so a patch on `session` still applies

        context, _ = await self()  # attach, starting Chrome if it isn't running
        try:
            return await asyncio.wait_for(self._new_window(context, position, label), session.NEW_WINDOW_TIMEOUT)
        except asyncio.TimeoutError as exc:
            raise BrowserUnavailable(NO_WINDOW) from exc

    async def _new_window(self, context: Any, position: tuple[int, int] | None, label: str) -> tuple[Any, PageLike]:
        cdp = await self._browser.new_browser_cdp_session()
        tag = "arvex-" + uuid.uuid4().hex[:8]
        try:
            made = await cdp.send("Target.createTarget",
                                  {"url": "about:blank#" + tag, "newWindow": True, "background": True})
            page = None
            while page is None:  # bounded by NEW_WINDOW_TIMEOUT in the caller
                page = next((p for p in context.pages if str(p.url).endswith("#" + tag)), None)
                if page is None:
                    await asyncio.sleep(0.05)
            if position is not None:
                try:
                    window = await cdp.send("Browser.getWindowForTarget", {"targetId": made["targetId"]})
                    await cdp.send("Browser.setWindowBounds", {"windowId": window["windowId"], "bounds": {
                        "left": int(position[0]), "top": int(position[1]), "windowState": "normal"}})
                except Exception as exc:  # the window is open, only on the wrong screen
                    log.warning("Couldn't move an ARVEX browser window to its screen (%s)", type(exc).__name__)
        finally:
            try:
                await cdp.detach()
            except Exception:
                pass
        await set_label(page, label)
        return context, page
