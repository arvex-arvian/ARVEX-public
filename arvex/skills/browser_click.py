"""BrowserClickTool, the browser_ tool that presses a button after a yes (#1745: moved from browser.py)."""

from __future__ import annotations

import asyncio

from ..browser import BrowserSession, is_harmless_button, is_risky_button
from ..browser.pool import CONFIRM_WAIT, FILLING, NO_ANSWER, STILL_FILLING
from ..confirm import ANSWER_SECONDS
from ..tools import Tier, ToolContext, ToolResult
from .browser_base import BrowserTool
from .browser_sitelist import ACTION_SECONDS, QUESTION_SECONDS, SLOW_CLICK, SLOW_PAGE, WINDOW_PROP, _host_name
from .web import _plain


class BrowserClickTool(BrowserTool):
    name = "browser_click"
    description = ("Press a button on the page in ARVEX's browser, by its name. Every button except view-only ones "
                   "(show more, next page, close) asks the user first; the system asks, so never ask twice. Only "
                   "press a button that submits, sends, posts, publishes, pays, orders, deletes, signs in or up, "
                   "or confirms when the user named that button in this request.")
    input_schema = {"type": "object", "properties": {"name": {"type": "string", "maxLength": 120},
                                                     "window": WINDOW_PROP},
                    "required": ["name"]}
    # The spoken yes is asked inside run(), so the timeout covers the queue behind another window's question,
    # the question and two answer windows. The page steps around it keep their own ACTION_SECONDS each.
    timeout = 2 * ACTION_SECONDS + CONFIRM_WAIT + QUESTION_SECONDS + 2 * ANSWER_SECONDS

    @staticmethod
    def _queued(args: dict) -> bool:
        """A call that names its window asks its question inside run(), in the pool's queue, so two windows never
        ask at once. Decided from the arguments alone, so tier_for and run() always agree on who asks."""
        return bool(" ".join(str(args.get("window") or "").split()))

    def tier_for(self, args: dict) -> Tier:
        if is_harmless_button(str(args.get("name", ""))) or self._queued(args):
            return self.tier
        return Tier.CONFIRM

    def _press(self, button: str, session: BrowserSession) -> str:
        """The question's words: "Fiverr: press Save" when two or more windows are open, so each yes names its
        site; "Press Save on Fiverr" as before with one."""
        if self.parallel():
            return f"{_host_name(session)}: press {button[:60]}"
        return f"Press {button[:60]} on {_host_name(session)}"

    def describe(self, args: dict) -> str | None:
        return self._press(" ".join(str(args.get("name", "")).split()), self.peek(args))

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        from . import browser  # ACTION_SECONDS read on the old module, where tests patch it (#1745)

        window = self.window(args)
        session = window.session if window is not None else self.session
        asked = " ".join(str(args.get("name", "")).split())
        try:
            real = await asyncio.wait_for(session.resolve_button(asked), browser.ACTION_SECONDS)
        except asyncio.TimeoutError:
            return ToolResult(SLOW_PAGE.format(site=_host_name(session)), ok=False)
        if real is None:
            return ToolResult(f"I can't find a button called {asked[:60]} on this page.", ok=False)
        # Judged on the button actually found. Asked once already (tier_for) when Claude named this same button.
        queued = self._queued(args)
        already = not queued and not is_harmless_button(asked) and _plain(asked) == _plain(real)
        if not is_harmless_button(real) and not already:
            ok: bool | None = False
            if ctx.confirm is not None:
                details = {"describe": self._press(real, session), "button": real, "site": _host_name(session)}
                if queued and window is not None and self.pool is not None:  # one question at a time across windows
                    ok = await self.pool.confirm(window, real, lambda: ctx.confirm(Tier.CONFIRM, details))
                    if ok is None:
                        return ToolResult(NO_ANSWER.format(site=_host_name(session), button=real[:60]), ok=False)
                else:
                    ok = await ctx.confirm(Tier.CONFIRM, details)
            if not ok:
                return ToolResult(f"Not pressed: {real} needs a clear yes.", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("cancelled", ok=False)
        if window is not None and window.state == FILLING:  # a fill started while this click waited for its yes
            return ToolResult(STILL_FILLING.format(site=window.name), ok=False)
        try:
            line = await asyncio.wait_for(session.click(real), browser.ACTION_SECONDS)
        except asyncio.TimeoutError:
            return ToolResult(SLOW_CLICK.format(site=_host_name(session), button=real[:60]), ok=False)
        if is_risky_button(real):
            line += " Have a look to check it went through."
        return ToolResult(line)
