"""The browser skill's site list, spoken lines and small helpers (#1745: moved here from browser.py)."""

from __future__ import annotations

import logging
import re

from ..browser import BrowserSession, BrowserSite
from .web import SITES, _plain

log = logging.getLogger("arvex.skills.browser")  # the old module's name, so log records keep their logger (#1745)

# Known to the browser but only opened once listed in ARVEX_BROWSER_SITES: some of these limit automation,
# and that is Dilshan's call.
EXTRA_SITES: dict[str, BrowserSite] = {s.key: s for s in (
    BrowserSite("upwork", "Upwork", "https://www.upwork.com/"),
    BrowserSite("fiverr", "Fiverr", "https://www.fiverr.com/"),
    BrowserSite("gumroad", "Gumroad", "https://gumroad.com/"),
    BrowserSite("linkedin", "LinkedIn", "https://www.linkedin.com/"),
    BrowserSite("pinterest", "Pinterest", "https://www.pinterest.com/"),
    BrowserSite("youtube_studio", "YouTube Studio", "https://studio.youtube.com/"),
    BrowserSite("pph", "People Per Hour", "https://www.peopleperhour.com/"),  # #1077: spoken with spaces
)}
_EXTRA_ALIASES = {"you tube studio": "youtube_studio", "linked in": "linkedin", "peopleperhour": "pph",
                  "p p h": "pph"}

READ_CHARS = 8000  # page text handed to Claude per read
MAX_FIELDS = 40  # fields in one browser_fill call
ACTION_SECONDS = 10.0  # one page step: finding a button, pressing it
QUESTION_SECONDS = 15.0  # speaking a click question and its "say that again"

NOT_LISTED = "{site} isn't on my browser list, so I've left it. You can add it in my settings on the PC."
STARTING = "Starting my browser."
IDLE = "My browser wasn't doing anything."
STOPPED = "Stopped. The window's still open."
STOPPED_AFTER = "Stopped after {done} of {total} fields. The window's still open."
SLOW_PAGE = "{site} didn't answer in time, so I didn't press anything."
SLOW_CLICK = "{site} didn't answer in time after I pressed {button}. Have a look to check what happened."


def known_sites() -> dict[str, BrowserSite]:
    """Every site the browser knows by name: the web skill's table and the extra sites."""
    sites = {s.key: BrowserSite(s.key, s.name, s.home) for s in SITES.values()}
    sites.update(EXTRA_SITES)
    return sites


def browser_sites(raw: str) -> dict[str, BrowserSite]:
    """The browser list: the web table, plus ARVEX_BROWSER_SITES entries. Bad entries are logged and skipped."""
    allowed = {s.key: BrowserSite(s.key, s.name, s.home) for s in SITES.values()}
    for entry in (e.strip() for e in (raw or "").split(",")):
        if not entry:
            continue
        if "=" in entry:
            name, url = (p.strip() for p in entry.split("=", 1))
            site = BrowserSite(re.sub(r"\W+", "_", name.lower()).strip("_"), name, url)
            if not name or not site.owns(url) or "@" in url:
                log.warning("ARVEX_BROWSER_SITES: %r is not a name=https://address entry; skipped", name or entry)
                continue
            allowed[site.key] = site
        elif entry.lower() in EXTRA_SITES:
            allowed[entry.lower()] = EXTRA_SITES[entry.lower()]
        else:
            log.warning("ARVEX_BROWSER_SITES: unknown site %r skipped", entry)
    return allowed


def find_site(spoken: str, sites: dict[str, BrowserSite]) -> BrowserSite | None:
    """The site with this plain name, key or alias, from `sites` and then the known ones."""
    from .web import find_site as web_find

    pool = {**known_sites(), **sites}
    t = _plain(spoken)
    for words in (t, re.sub(r"^the\s+", "", t)):
        for site in pool.values():
            if words in (site.key.replace("_", " "), site.name.lower()):
                return site
        if words in _EXTRA_ALIASES:
            return pool[_EXTRA_ALIASES[words]]
        found = web_find(words)
        if found is not None:
            return pool.get(found.key)
    return None


def _host_name(session: BrowserSession) -> str:
    return session.site.name if session.site is not None else "the page"


# Which window a call is for, once more than one is open (#1035). Left out, it means "the only window".
WINDOW_PROP = {"type": "string", "maxLength": 60}


def _or_list(names: list[str]) -> str:
    """"A or B", "A, B or C"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
