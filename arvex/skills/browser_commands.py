"""The browser skill's spoken commands at work: open, stop, status, screens, and the tool gate (#1745: moved
from browser.py)."""

from __future__ import annotations

import asyncio
import logging

from ..browser import BrowserSession, BrowserUnavailable, PoolFull
from ..browser.pool import JOB_PREFIX, NO_SUCH_WINDOW, number_word, say_list
from ..jobs import spoken_summary
from ..screens import save_choice
from ..tools import Tool
from . import SkillContext
from .browser_sitelist import IDLE, STARTING, STOPPED, STOPPED_AFTER, find_site
from .browser_words import (
    SCREENS_FACE_DROPPED,
    SCREENS_FACE_ONLY,
    SCREENS_MISSING,
    SCREENS_SAVED,
    SCREENS_SAVED_OPEN,
    SCREENS_UNKNOWN,
    _screens_phrase,
)

log = logging.getLogger("arvex.skills.browser")  # the old module's name, so log records keep their logger (#1745)


class BrowserCommandsMixin:
    """BrowserSkill's command handlers, moved here verbatim (#1745)."""

    async def _open(self, session: BrowserSession, words: str):
        site = find_site(words, session.sites)
        assert site is not None and self.pool is not None
        if not session.connected:
            yield STARTING + " "
        try:
            yield (await self.pool.open(site.key)).line
        except PoolFull as full:
            yield full.line
        except BrowserUnavailable as exc:
            yield exc.line

    def _stop_all(self) -> str:
        assert self.browser is not None and self.pool is not None
        stopped = self.pool.abort()
        if len(stopped) >= 2:
            return self.pool.stop_line(stopped, one=False)
        was = stopped[0][1] if stopped else self.browser.abort()
        if was is None:
            return IDLE
        done, total = was
        return STOPPED_AFTER.format(done=done, total=total) if done else STOPPED

    def _stop_one(self, key: str) -> str:
        assert self.pool is not None
        stopped = self.pool.abort(key)
        if not stopped:
            site = self.pool.sites[key]
            shown = say_list([w.name for w in self.pool.live()]) or "none"
            return NO_SUCH_WINDOW.format(site=site.name, open=shown)
        return self.pool.stop_line(stopped, one=True)

    def _status(self, ctx: SkillContext) -> str:
        assert self.pool is not None
        text = self.pool.status()
        jobs = getattr(getattr(ctx.assistant, "jobs", None), "running", None)
        others = [j for j in jobs() if not j.label.startswith(JOB_PREFIX)] if callable(jobs) else []
        return text + (" " + spoken_summary(others) if others else "")

    async def _choose_screens(self, wanted: list[int]) -> str:
        """"Use screens three and four for your browser": save the list unless it can't be used. Only the screen
        listing and the file write run in a thread; the pool is read on the loop."""
        assert self.pool is not None
        wanted = list(dict.fromkeys(n for n in wanted if n))
        available = await asyncio.to_thread(self._available)
        if not available:
            return SCREENS_UNKNOWN
        if any(n not in available for n in wanted):
            return SCREENS_MISSING.format(n=number_word(len(available)))
        face = self.pool.face()
        usable = [n for n in wanted if n != face]
        if not usable:
            return SCREENS_FACE_ONLY
        self._chosen = usable
        await asyncio.to_thread(save_choice, self._saved, browser=usable)
        if len(usable) < len(wanted):
            line = SCREENS_FACE_DROPPED.format(face=number_word(face or 0), screens=_screens_phrase(usable))
        else:
            line = SCREENS_SAVED.format(screens=_screens_phrase(usable))
        return line + (SCREENS_SAVED_OPEN if self.pool.live() else "")


async def _gate(ctx: SkillContext, tool: Tool, args: dict) -> str | None:
    """The same gate as the tool path: pause, switched off, blocked, or a no from the confirmer."""
    brain = getattr(ctx.assistant, "brain", None)
    policy = getattr(brain, "policy", None)
    if policy is None:  # no brain, no way to ask: do nothing rather than act unchecked
        return "I can't do that just now."
    pause = getattr(brain, "pause", None)
    if pause is not None and pause.paused:
        log.info("Refused tool %s: tools are paused", tool.name)
        return "My tools are paused, so I've left it alone."
    if await policy.authorize(tool, args, brain.confirm):
        return None
    if not policy.is_enabled(tool.name):
        return "My browser is switched off."
    return "Understood. I've left it."
