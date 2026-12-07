"""The web skill's Claude tool, `open_site`, and its screen argument. Split from web.py (#1748)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..tools import Tier, Tool, ToolContext, ToolResult
from ._web_browser import _count_word
from ._web_sites import _ALL_SITE, ALL_REPORTS, MAX_QUERY, MAX_SCREEN, REPORTS, SITES, UNKNOWN

if TYPE_CHECKING:  # the annotation only; never imported at run time, so no import cycle
    from .web import Web


def screen_arg(value: object) -> int | None:
    """The tool's optional screen number. Raises ValueError for anything but a whole number."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("not a screen number")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdecimal():
        return int(value)
    raise ValueError("not a screen number")


class OpenSiteTool(Tool):
    name = "open_site"
    description = ("Open a well-known website in the default browser, or search it. 'site' is one of the listed "
                   "names; 'query' (optional) are the search words; 'screen' (optional) opens it maximised on "
                   "that screen, numbered like Windows Settings. Only these sites; never other addresses.")
    input_schema = {
        "type": "object",
        "properties": {
            "site": {"type": "string", "enum": [*SITES, ALL_REPORTS],
                     "description": "Which site, or all_reports for every dashboard, each in its own tab"},
            "query": {"type": "string", "description": "Words to search for on that site (optional)"},
            "screen": {"type": "integer", "minimum": 1, "maximum": MAX_SCREEN,
                       "description": "Screen number to open it on (optional)"},
        },
        "required": ["site"],
    }
    tier = Tier.SAFE
    timeout = 10.0
    untrusted = False

    def __init__(self, web: Web) -> None:
        self.web = web

    def describe(self, args: dict) -> str | None:
        key = str(args.get("site", ""))
        site = _ALL_SITE if key == ALL_REPORTS else SITES.get(key)
        if site is None:
            return None
        query = str(args.get("query") or "").strip()[:MAX_QUERY].strip()
        try:
            screen = screen_arg(args.get("screen"))
        except ValueError:
            screen = None
        where = f" on screen {screen}" if screen is not None else ""
        if site is _ALL_SITE:
            return f"open all {_count_word(len(REPORTS))} reports{where}"
        return f"search {site.name} for {query}{where}" if query else f"open {site.name}{where}"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        key = str(args.get("site", ""))
        site = _ALL_SITE if key == ALL_REPORTS else SITES.get(key)
        if site is None:
            return ToolResult(UNKNOWN, ok=False)
        try:
            screen = screen_arg(args.get("screen"))
        except ValueError:
            return ToolResult("Which screen? Give me its number.", ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Stopped.", ok=False)
        if site is _ALL_SITE:
            if str(args.get("query") or "").strip():
                return ToolResult("I can't search the reports.", ok=False)
            text, ok = await self.web.open_many([SITES[k] for k in REPORTS], screen)
            ctx.log.info("Tool open_site: %s %s", ALL_REPORTS, "ok" if ok else "failed")
            return ToolResult(text, ok=ok)
        text, ok = await self.web.open(site, str(args.get("query") or ""), screen)
        ctx.log.info("Tool open_site: %s %s", site.key, "ok" if ok else "failed")
        return ToolResult(text, ok=ok)
