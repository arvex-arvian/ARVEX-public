"""Open a website, or search one, by voice: "open YouTube", "search YouTube for lo-fi", "google ramen".

Only https addresses built from the fixed table below are ever opened, never text the user said or
Claude wrote. Search words are URL-encoded into a table template. Opening is a SAFE tool. The voice
command and the Claude tool share the same code and the same gate (`ToolPolicy.authorize`), so a
switched-off tool stays off on both paths.

A trailing "on screen 2" (or display, monitor; 1 to 9 as digits or words) opens a new maximised
Chrome window on that screen, numbered like Windows Settings (ARVEX_SCREEN_NUMBERS), in the
ARVEX_CHROME_PROFILE profile (#947).

"Open all reports" (or "show me everything") opens every dashboard in `REPORTS`, each in its own tab:
one default-browser tab each, or all of them in one Chrome window on the named screen (#928).

Split into small modules (#1748): the site table, the host allow-list and the URL checks in `_web_sites`, the
browser and the blocking open steps of `Web` in `_web_browser`, the phrases and matching in `_web_phrases`, the
`open_site` tool in `_web_tool`, the tool list, running a request and its gate in `_web_run`. `OPEN_TIMEOUT`,
`Web.open`, `Web.open_many` and `WebSkill.setup` stay here, because tests patch `OPEN_TIMEOUT` and `list_monitors`
on this module.
"""

from __future__ import annotations

import asyncio
import logging
import os  # noqa: F401
import re  # noqa: F401
import subprocess  # noqa: F401
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass  # noqa: F401
from typing import Protocol  # noqa: F401
from urllib.parse import quote, urlsplit  # noqa: F401

from ..apps import chrome_window_args, find_chrome  # noqa: F401
from ..monitors import (  # noqa: F401
    Monitor,
    list_monitors,
    missing_screen,
    renumber,
    screen_by_number,
    window_box,
)
from ..screens import parse_order
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext, env_str
from ._web_browser import Browser, RealBrowser, _count_word, _no_chrome, _no_screens, _OpenMixin
from ._web_phrases import (  # noqa: F401
    _ALL,
    _APP,
    _GOOGLE,
    _LOOK_UP,
    _NUMBER_WORDS,
    _ON_SCREEN,
    _OPEN,
    _OPEN_SEARCH,
    _SEARCH_ON,
    _MatchMixin,
)
from ._web_run import _RunMixin
from ._web_sites import (  # noqa: F401
    _ALL_SITE,
    _ALLOWED_HOSTS,
    _BY_NAME,
    _FILLER,
    ALL_REPORTS,
    MAX_QUERY,
    MAX_QUERY_WORDS,
    MAX_SCREEN,
    NO_CHROME,
    REPORTS,
    SITES,
    TAB_GAP,
    UNKNOWN,
    Site,
    _n,
    _plain,
    _site,
    build_url,
    find_site,
    is_allowed,
)
from ._web_tool import OpenSiteTool, screen_arg  # noqa: F401

log = logging.getLogger(__name__)

OPEN_TIMEOUT = 5.0  # seconds to wait for the browser launch


class Web(_OpenMixin):
    """The one place a page is opened, shared by the voice command and the tool."""

    def __init__(self, browser: Browser, screens: Callable[[], list[Monitor]] = _no_screens,
                 chrome: Callable[[], str | None] = _no_chrome, chrome_profile: str = "",
                 tab_gap: float = TAB_GAP) -> None:
        self.browser = browser
        self.tab_gap = tab_gap
        self.screens = screens  # the monitors, numbered like Windows Settings
        self.chrome = chrome  # chrome.exe, or None
        self.chrome_profile = chrome_profile

    async def open(self, site: Site, query: str | None = None, screen: int | None = None) -> tuple[str, bool]:
        """What ARVEX says, and whether the page was really opened."""
        q = (query or "").strip()[:MAX_QUERY].strip()
        if q and site.search is None:
            return f"I can't search {site.name}.", False
        try:
            url = build_url(site, q)
            if not is_allowed(url):
                log.warning("Refused an address outside the site table: %s", site.key)
                return f"I couldn't open {site.name}.", False
            said, ok = await asyncio.wait_for(asyncio.to_thread(self._open, url, screen), OPEN_TIMEOUT)
        except Exception:  # OSError from Windows, a timeout, a bad table entry: say so, carry on
            log.warning("Could not open site %s", site.key)
            return f"I couldn't open {site.name}.", False
        if said:
            return said, ok
        where = f" on screen {screen}" if screen is not None else ""
        return (f"Searching {site.name} for {q}{where}." if q else f"Opening {site.name}{where}."), True

    async def open_many(self, sites: Sequence[Site], screen: int | None = None) -> tuple[str, bool]:
        """Open each site's home page in its own tab. Every address is checked first: one refusal opens nothing."""
        urls = [s.home for s in sites]
        for site, url in zip(sites, urls, strict=True):
            if not is_allowed(url):
                log.warning("Refused an address outside the site table: %s", site.key)
                return "I couldn't open the reports.", False
        opened: list[bool] = []  # one entry per tab tried, filled in by the thread
        stop = threading.Event()
        try:
            said, ok = await asyncio.wait_for(
                asyncio.to_thread(self._open_many, urls, screen, opened, stop), OPEN_TIMEOUT + 0.5 * len(urls))
        except asyncio.CancelledError:  # "stop", Esc or a new trigger cut the turn short: no more tabs open
            stop.set()
            raise
        except Exception:  # OSError from Windows, a timeout: say what did open, carry on
            stop.set()
            log.warning("Could not open all of %d sites", len(urls))
            return self._partial(sites, opened), any(opened)
        if said is not None and not ok:
            return said, False  # a missing screen
        if not all(opened) or len(opened) < len(sites):
            return self._partial(sites, opened), any(opened)
        if said:
            return said, True
        where = f" on screen {screen}" if screen is not None else ""
        return f"Opening all {_count_word(len(sites))} reports{where}.", True


class WebSkill(_MatchMixin, _RunMixin, Skill):
    name = "web"
    order = 90  # before apps (100): a known site name is ours, "open the X app" is theirs

    def __init__(self, browser: Browser | None = None, web: Web | None = None) -> None:
        self.browser = browser
        self.web: Web | None = web or (Web(browser) if browser is not None else None)

    def setup(self, ctx: SkillContext) -> bool:
        if self.browser is None and self.web is None:
            if sys.platform != "win32":
                log.info("Web skill needs Windows")
                return False
            order = parse_order(str(getattr(ctx.settings, "screen_numbers", "") or ""))
            self.browser = RealBrowser()
            self.web = Web(self.browser, screens=lambda: renumber(list_monitors(), order), chrome=find_chrome,
                           chrome_profile=env_str("ARVEX_CHROME_PROFILE", "").strip())
        return True
