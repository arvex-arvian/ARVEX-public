"""BrowserTool, the base of the browser_ tools: picks the window a call is for (#1745: moved from browser.py)."""

from __future__ import annotations

from ..browser import BrowserPool, BrowserSession, BrowserUnavailable, BrowserWindow
from ..browser.pool import FILLING, NO_SUCH_WINDOW, STILL_FILLING, WHICH, say_list
from ..tools import Tool, ToolContext, ToolResult
from .browser_sitelist import ACTION_SECONDS, _or_list, find_site


class BrowserTool(Tool):
    untrusted = True
    timeout = ACTION_SECONDS

    def __init__(self, session: BrowserSession, pool: BrowserPool | None = None) -> None:
        self.session = session
        self.pool = pool

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            return await self.act(args, ctx)
        except BrowserUnavailable as exc:
            return ToolResult(exc.line, ok=False)

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise NotImplementedError

    def window(self, args: dict) -> BrowserWindow | None:
        """The window this call is for: the one named, else the only one. Raises with the question to ask when
        two or more are open and none is named, so nothing runs on a guess, and while that window is being filled
        in the background, so nothing presses or reads half a form."""
        pool = self.pool
        if pool is None:
            return None
        live = pool.live()
        named = " ".join(str(args.get("window") or "").split())
        if named:
            site = find_site(named, self.session.sites)
            found = pool.get(site.key) if site is not None else None
            if found is None:
                shown = say_list([w.name for w in live]) or "none"
                raise BrowserUnavailable(NO_SUCH_WINDOW.format(site=site.name if site else named[:40], open=shown))
        elif len(live) >= 2:
            raise BrowserUnavailable(WHICH.format(sites=_or_list([w.name for w in live])))
        else:
            found = live[0] if live else None
        if found is not None and found.state == FILLING:
            raise BrowserUnavailable(STILL_FILLING.format(site=found.name))
        return found

    def target(self, args: dict) -> BrowserSession:
        window = self.window(args)
        return window.session if window is not None else self.session

    def peek(self, args: dict) -> BrowserSession:
        """The session for a description: never raises, falls back to the first window."""
        try:
            return self.target(args)
        except BrowserUnavailable:
            return self.session

    def parallel(self) -> bool:
        return self.pool is not None and len(self.pool.live()) >= 2
