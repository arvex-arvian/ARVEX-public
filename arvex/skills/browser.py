"""ARVEX's own browser (#893): "open Upwork in your browser", "stop the browser", and the browser_ tools.

ARVEX fills forms in a Chrome window of its own (see `arvex/browser/`), so Dilshan's mouse, keyboard
and front window stay as they were. Only sites on the browser list open: the web skill's table, plus
`ARVEX_BROWSER_SITES` (keys of the extra sites below, or name=https://address entries). Every tool goes
through ToolPolicy. After `browser_read` the turn is tainted, so a fill needs one yes per form; a click
on a button that sends, pays, deletes or signs up asks again on the button's real name through
`ToolContext.confirm`, and no clear yes means nothing is clicked.

"Fill this form" is not a command here: Claude does it with the tools, from what Dilshan said.
Most of the code now lives in the browser_* modules; its names are imported back here (#1745).
"""

from __future__ import annotations

import asyncio  # noqa: F401
import logging
import re  # noqa: F401
import sys
from collections.abc import Awaitable, Callable  # noqa: F401
from pathlib import Path
from typing import Any

from ..browser import (  # noqa: F401
    BrowserPool,
    BrowserSession,
    BrowserSite,
    BrowserUnavailable,
    BrowserWindow,
    PoolFull,
    is_harmless_button,
    is_risky_button,
)
from ..browser.chrome import DEFAULT_PROFILE, Chrome
from ..browser.fields import report_line  # noqa: F401
from ..browser.pool import (  # noqa: F401
    CONFIRM_WAIT,
    DONE,
    FILLING,
    JOB_PREFIX,
    NO_ANSWER,
    NO_SUCH_WINDOW,
    READY,
    STILL_FILLING,
    WHICH,
    number_word,
    say_list,
)
from ..browser.pool import STOPPED as WINDOW_STOPPED  # noqa: F401
from ..browser.session import PlaywrightConnector
from ..commands import jobs_command  # noqa: F401
from ..confirm import ANSWER_SECONDS  # noqa: F401
from ..jobs import spoken_summary  # noqa: F401
from ..screens import SAVED_FILE, load_saved_browser, load_saved_face, save_choice  # noqa: F401
from ..tools import ImagePart, Tier, Tool, ToolContext, ToolResult  # noqa: F401
from ..vault.redact import REDACTOR  # noqa: F401
from . import Skill, SkillContext, env_int, env_str
from .browser_base import BrowserTool  # noqa: F401
from .browser_click import BrowserClickTool
from .browser_commands import BrowserCommandsMixin, _gate
from .browser_links import BrowserLinksMixin, _screen_spot  # noqa: F401
from .browser_pages import BrowserFillTool, BrowserOpenTool, BrowserReadTool, BrowserScreenshotTool, BrowserSelectTool
from .browser_sitelist import (  # noqa: F401
    _EXTRA_ALIASES,
    ACTION_SECONDS,
    EXTRA_SITES,
    IDLE,
    MAX_FIELDS,
    NOT_LISTED,
    QUESTION_SECONDS,
    READ_CHARS,
    SLOW_CLICK,
    SLOW_PAGE,
    STARTING,
    STOPPED,
    STOPPED_AFTER,
    WINDOW_PROP,
    _host_name,
    _or_list,
    browser_sites,
    find_site,
    known_sites,
)
from .browser_words import (  # noqa: F401
    _BROWSER,
    _N,
    _NS,
    _NUMBERS,
    _OPEN,
    _SCREEN,
    _SCREENS,
    _STOP,
    _STOP_ALL,
    _STOP_ONE,
    _USE,
    _YOUR,
    SCREENS_FACE_DROPPED,
    SCREENS_FACE_ONLY,
    SCREENS_MISSING,
    SCREENS_SAVED,
    SCREENS_SAVED_OPEN,
    SCREENS_UNKNOWN,
    BrowserMatchMixin,
    _screens_phrase,
)
from .web import SITES, UNKNOWN, _plain  # noqa: F401

log = logging.getLogger(__name__)


def browser_tools(session: BrowserSession, pool: BrowserPool | None = None) -> list[Tool]:
    return [BrowserOpenTool(session, pool), BrowserReadTool(session, pool), BrowserFillTool(session, pool),
            BrowserSelectTool(session, pool), BrowserClickTool(session, pool), BrowserScreenshotTool(session, pool)]


class BrowserSkill(BrowserLinksMixin, BrowserMatchMixin, BrowserCommandsMixin, Skill):
    name = "browser"
    order = 85  # before web (90): "open Gmail in your browser" is ours, "open Gmail" is web's

    def __init__(self, session: BrowserSession | None = None, pool: BrowserPool | None = None,
                 available_screens: Callable[[], list[int]] | None = None) -> None:
        self.browser = session
        self.pool = pool
        self._ctx: SkillContext | None = None
        self._env_screen = 0  # ARVEX_BROWSER_SCREEN: used when no list was spoken
        self._order = ""  # ARVEX_SCREEN_NUMBERS
        self._saved: Path | None = None  # data/screens.json
        self._chosen: list[int] | None = None  # the spoken list, also when it couldn't be saved
        self._available = available_screens or self._monitor_numbers
        if session is not None and pool is None:
            self.pool = self._make_pool(session, None)

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        self._order = str(getattr(ctx.settings, "screen_numbers", "") or "")
        db_path = getattr(ctx.settings, "db_path", None)
        self._saved = Path(db_path).parent / SAVED_FILE if db_path else None
        if self.browser is not None:
            return True
        if sys.platform != "win32":
            log.info("Browser skill needs Windows")
            return False
        profile = Path(env_str("ARVEX_CHROME_DIR", "").strip() or DEFAULT_PROFILE)
        port = env_int("ARVEX_CHROME_PORT", 0)
        self._env_screen = env_int("ARVEX_BROWSER_SCREEN", 0)
        chrome = Chrome(profile, port if 0 <= port <= 65535 else 0, position=self._first_spot)
        connector = PlaywrightConnector(chrome)
        self.browser = BrowserSession(browser_sites(env_str("ARVEX_BROWSER_SITES", "")), connector)
        self.pool = self._make_pool(self.browser, connector)
        return True

    async def close(self) -> None:
        if self.browser is not None:
            await self.browser.close()

    def tools(self) -> list[Tool]:
        return browser_tools(self.browser, self.pool) if self.browser is not None else []

    async def run(self, ctx: SkillContext, request: tuple[str, Any]):
        self._ctx = ctx
        kind, words = request
        session, pool = self.browser, self.pool
        if session is None or pool is None:
            return "I can't do that just now."
        if kind == "screens":
            return await self._choose_screens(words)
        if kind == "status":
            return self._status(ctx)
        if kind == "stop_one":
            return self._stop_one(words)
        if kind == "stop":
            return self._stop_all()
        tool = BrowserOpenTool(session, pool)
        args = {"site": words}
        said = tool.precheck(args)
        if said:
            return said
        refused = await _gate(ctx, tool, args)
        if refused:
            return refused
        return self._open(session, words)
