"""The post-upload check by voice (#1101): "did today's uploads go live okay?", "check my uploads".

Reads only: it refreshes the check with GET calls (at most REFRESH_TIMEOUT seconds), and when YouTube can't be
reached it says so and reads the last saved result. No call to Claude; nothing is posted or changed on YouTube.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ..youtube import postcheck
from ..youtube.analytics import YouTubeError
from . import Skill, SkillContext, strip_fillers
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)

REFRESH_TIMEOUT = 3.0  # seconds for the live refresh of every due Short, then the saved results are used
SAID_NOT_CONNECTED = "YouTube isn't connected yet. The setup guide shows how."

_ASK = re.compile(
    r"(?:did )?(?:(?:today s|my|the|our) )?uploads? go live (?:okay|ok|alright|right|fine|properly|correctly)"
    r"|(?:did )?(?:(?:today s|my|the|our) )?(?:uploads|shorts) (?:go|went) live (?:okay|ok|alright|right|fine)"
    r"|check (?:my|the|today s) (?:uploads|shorts)"
)


class YoutubePostcheckSkill(Skill):
    name = "youtube_postcheck"
    guest_ok = False

    def __init__(self, root: Path | None = None, client: postcheck.LiveVideos | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone()) -> None:
        self.root = root or ROOT
        self.client = client  # tests: a fake YouTube
        self.clock = clock

    def match(self, text: str) -> str | None:
        return "check" if _ASK.fullmatch(strip_fillers(text).replace("'", " ")) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        client = self.client or await asyncio.to_thread(postcheck.make_client)
        now = self.clock()
        if client is None:
            return SAID_NOT_CONNECTED
        try:
            results = await asyncio.wait_for(postcheck.check_due(self.root, client, now), REFRESH_TIMEOUT)
            reached = not any(r.stale for r in results)
        except (YouTubeError, asyncio.TimeoutError):
            results, reached = await asyncio.to_thread(postcheck.saved_results, self.root, now), False
        log.info("youtube_postcheck: %d Shorts, reached=%s", len(results), reached)
        return postcheck.spoken(results, reached)
