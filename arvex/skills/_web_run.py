"""The web skill's tool list, running a matched request and its gate, as a mixin of `WebSkill`. Split from web.py
(#1748)."""

from __future__ import annotations

import logging

from ..tools import Tool
from . import SkillContext
from ._web_sites import _ALL_SITE, ALL_REPORTS, REPORTS, SITES, UNKNOWN, Site
from ._web_tool import OpenSiteTool

log = logging.getLogger("arvex.skills.web")  # one logger name for the skill, as before (#1748)


class _RunMixin:
    """`tools`, `run` and `_gate` of `WebSkill`."""

    def tools(self) -> list[Tool]:
        return [OpenSiteTool(self.web)] if self.web else []

    async def run(self, ctx: SkillContext, request: tuple[str, str | None, int | None]) -> str:
        key, query, screen = request
        site = _ALL_SITE if key == ALL_REPORTS else SITES.get(key)
        if site is None:
            return UNKNOWN
        refused = await self._gate(ctx, OpenSiteTool(self.web), site, query, screen)
        if refused:
            return refused
        if self.web is None:
            return "I can't do that just now."
        if site is _ALL_SITE:
            return (await self.web.open_many([SITES[k] for k in REPORTS], screen))[0]
        return (await self.web.open(site, query, screen))[0]

    @staticmethod
    async def _gate(ctx: SkillContext, tool: Tool, site: Site, query: str | None,
                    screen: int | None = None) -> str | None:
        """The same gate as the tool path: pause, switched off, blocked, or a no from the confirmer."""
        brain = getattr(ctx.assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:  # no brain, no way to ask: do nothing rather than act unchecked
            return "I can't do that just now."
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:
            log.info("Refused tool %s: tools are paused", tool.name)
            return "My tools are paused, so I've left it alone."
        args: dict = {"site": site.key, "query": query or ""}
        if screen is not None:
            args["screen"] = screen
        if await policy.authorize(tool, args, brain.confirm):
            return None
        if not policy.is_enabled(tool.name):
            return "Opening websites is switched off."
        return f"Understood. I haven't opened {site.name}."
