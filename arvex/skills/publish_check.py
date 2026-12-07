"""The publish check by voice (#1102): "did everything I published go live okay?", "check my listings".

Reads only: it refreshes the check with GET calls (at most REFRESH_TIMEOUT seconds), and when the pages can't be
reached it says so and reads the last saved result. No call to Claude; nothing is posted or changed anywhere.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ..publish import check, runsheet
from ..publish.fetch import AiohttpFetcher, Fetcher
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

REFRESH_TIMEOUT = 3.0  # seconds for the live refresh of every due item, then the saved results are used

_ASK = re.compile(
    r"(?:did )?(?:everything|all|anything) (?:i|we) published go live (?:okay|ok|alright|right|fine|properly|correctly)"
    r"|check (?:my|the|our) (?:listings|published (?:items|things|work))"
)


class PublishCheckSkill(Skill):
    name = "publish_check"
    guest_ok = False

    def __init__(self, root: Path | None = None, fetcher: Fetcher | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone()) -> None:
        self.root = root or runsheet.ROOT
        self.fetcher = fetcher  # tests: a fake page fetcher
        self.clock = clock

    def match(self, text: str) -> str | None:
        return "check" if _ASK.fullmatch(strip_fillers(text).replace("'", " ")) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        now = self.clock()
        try:
            results = await asyncio.wait_for(check.check_due(self.root, self.fetcher or AiohttpFetcher(), now),
                                             REFRESH_TIMEOUT)
            reached = not any(r.stale and not r.by_hand for r in results)
        except asyncio.TimeoutError:
            results, reached = await asyncio.to_thread(check.saved_results, self.root), False
        log.info("publish_check: %d items, reached=%s", len(results), reached)
        return check.spoken(results, reached)
