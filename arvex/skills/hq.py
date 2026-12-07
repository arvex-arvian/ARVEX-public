"""Open ARVEX HQ (the one-page office app) on a tab by voice: "open the office", "show live", "show work", "show jobs".

The other HQ tabs open only with "HQ" or "office" in front: "open HQ inbox", "show HQ charts", "open office earnings",
"show the HQ summary tab", and likewise videos, team, tickets, watch ("bug watch"), tree, cards, gallery and drums
("drum studio"). Said alone ("show inbox", "open earnings", "show the summary", "open the gallery") those words stay
with the skills that own them today.

The address comes from ARVEX_HQ_URL (https, a `.ts.net` host), the tab only from the fixed table below,
never from spoken words. HQ always opens in the ARVEX_CHROME_PROFILE profile of Chrome. If that profile
or Chrome is missing it refuses, and never falls back to the default browser (which may be the work
profile). Same gate as `open_site` (`ToolPolicy.authorize`, pause).
"""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import sys
from collections.abc import Callable
from urllib.parse import urlsplit

from ..apps import chrome_tab_args, find_chrome
from . import Skill, SkillContext, env_str, strip_fillers
from .web import OPEN_TIMEOUT, OpenSiteTool, Site, WebSkill

log = logging.getLogger(__name__)

# tab -> spoken names (plain text, without a leading "the" and a trailing "tab"/"page")
HQ_TABS: dict[str, tuple[str, ...]] = {
    "map": ("office", "hq", "h q", "age queue", "map", "office map"),
    "live": ("live", "office live"),
    "work": ("work", "tickets", "office work"),
    "usage": ("hq usage", "h q usage", "age queue usage"),  # "usage", "office usage": web's usage dashboard
    "jobs": ("jobs", "office jobs"),
}
# tab -> names that open it only after "HQ" or "office" ("open HQ inbox"): alone they belong to mail, web and others
HQ_PREFIXED_TABS: dict[str, tuple[str, ...]] = {
    "inbox": ("inbox",),
    "charts": ("charts",),
    "earn": ("earn", "earnings"),
    "videos": ("videos",),
    "team": ("team",),
    "tickets": ("tickets",),
    "watch": ("watch", "bug watch"),
    "tree": ("tree", "office tree"),
    "summary": ("summary", "sum"),
    "cards": ("cards",),
    "gallery": ("gallery",),
    "drums": ("drums", "drum studio"),  # #2168: how to open the drum studio; the camera never starts from HQ
}
HQ_TABS.update({tab: () for tab in HQ_PREFIXED_TABS})  # every key is a hash hq.js's tabFromHash accepts
_TAB_BY_NAME = {name: tab for tab, names in HQ_TABS.items() for name in names}
_PREFIXED_BY_NAME = {name: tab for tab, names in HQ_PREFIXED_TABS.items() for name in names}
_PREFIX = re.compile(r"(?:hq|h q|age queue|office)\s+(.+)")
_HQ_PREFIX = re.compile(r"(?:hq|h q|age queue)\s+(.+)")  # "HQ weather": HQ, but a tab it doesn't have
_SPOKEN = {"earn": "earnings"}  # what ARVEX says for a tab whose hash isn't a word

NO_URL = "HQ's address isn't set, so I haven't opened it."
NO_PROFILE = "I don't know which Chrome profile to use for HQ, so I haven't opened it."
NO_CHROME = "I couldn't find Chrome, so I haven't opened HQ."
FAILED = "I couldn't open HQ."
_COMMAND = re.compile(r"(?:open|go to|pull up|show me|show)\s+(.+)")
_HQ_SITE = Site("hq", "HQ", "https://hq.invalid/", None)  # only its key and name go to the gate


def _name(spoken: str) -> str:
    plain = re.sub(r"^the\s+", "", strip_fillers(spoken))
    return re.sub(r"\s+(?:tab|page)$", "", plain)


def _known_tab(plain: str) -> str | None:
    """The tab a plain spoken name opens, else None. "office usage" is None: it is web's usage dashboard."""
    tab = _TAB_BY_NAME.get(plain)
    if tab is None and (found := _PREFIX.fullmatch(plain)):
        tab = _PREFIXED_BY_NAME.get(found.group(1)) or _TAB_BY_NAME.get(found.group(1))
    return tab


def hq_tab(spoken: str) -> tuple[str, bool]:
    """(tab, known). An unknown tab name opens the map."""
    tab = _known_tab(_name(spoken))
    return (tab, True) if tab else ("map", False)


def hq_base(value: str) -> str | None:
    """The HQ address from ARVEX_HQ_URL if it is https on a .ts.net host with no login part, else None."""
    value = value.strip()
    try:
        parts = urlsplit(value)
        ok = (parts.scheme == "https" and (parts.hostname or "").endswith(".ts.net") and parts.username is None
              and not parts.fragment and not any(c.isspace() for c in value))
    except ValueError:
        return None
    return value if ok else None


def hq_url(base: str, tab: str) -> str:
    """`base` with the tab's deep link. The tab must be one of HQ_TABS."""
    if tab not in HQ_TABS:
        raise ValueError("unknown HQ tab")
    return f"{base}#{tab}"


def _start(args: list[str]) -> None:
    subprocess.Popen(args)  # a list, never a shell


class HqSkill(Skill):
    name = "hq"
    order = 85  # before web (90): "open the office" and "show the map" are HQ, "open google maps" is not

    def __init__(self, start: Callable[[list[str]], None] = _start, chrome: Callable[[], str | None] | None = None,
                 base: str | None = None, profile: str | None = None) -> None:
        self._start = start
        self._chrome = chrome or find_chrome
        self.base = base
        self.profile = profile

    def setup(self, ctx: SkillContext) -> bool:
        if self._start is _start and sys.platform != "win32":
            log.info("HQ skill needs Windows")
            return False
        if self.base is None:
            self.base = env_str("ARVEX_HQ_URL", "")
        if self.profile is None:
            self.profile = env_str("ARVEX_CHROME_PROFILE", "").strip()
        return True

    def match(self, text: str) -> str | None:
        """The spoken HQ name ("the office", "live") of a short open/show command, else None."""
        t = strip_fillers(text)
        found = _COMMAND.fullmatch(t)
        if not found or len(t.split()) > 6:
            return None
        target = found.group(1)
        plain = _name(target)
        if plain == "office" and not target.startswith("the "):
            return None  # bare "open office" is Microsoft or LibreOffice: the apps skill
        if _known_tab(plain) or _HQ_PREFIX.fullmatch(plain):
            return target
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        tab, known = hq_tab(request)
        refused = await WebSkill._gate(ctx, OpenSiteTool(None), _HQ_SITE, None)  # type: ignore[arg-type]
        if refused:
            return refused
        said = await self.open_tab(tab)
        if said is not None:
            return said
        if known:
            return f"Opening HQ on {_SPOKEN.get(tab, tab)}."
        return "HQ has no tab by that name, so I've opened the map."

    async def open_tab(self, tab: str) -> str | None:
        """Open HQ on `tab`. None when it was opened, else the one line ARVEX says (nothing was opened)."""
        base = hq_base(self.base or "")
        if base is None:
            return NO_URL
        exe = self._chrome()
        if exe is None:
            return NO_CHROME
        try:
            args = chrome_tab_args(exe, hq_url(base, tab), (self.profile or "").strip())
        except ValueError:
            return NO_PROFILE
        try:
            await asyncio.wait_for(asyncio.to_thread(self._start, args), OPEN_TIMEOUT)
        except Exception:  # OSError from Windows, a timeout: say so, carry on
            log.warning("Could not open HQ")
            return FAILED
        return None
