"""YouTube channel numbers by voice (#848): "how's the channel doing?", "which Short did best?", the report.

Matched locally with no call to Claude, and no number ever reaches Claude (titles reach it only through
`youtube_ideas`, #1118). The numbers come from
`arvex.youtube.analytics` and are cached for 10 minutes, so a follow-up question makes no second fetch. The
log records only the command, `ok` or the error type, and the time taken.

Split (#1751): what is said aloud lives in `_youtube_stats_spoken.py`, re-exported here, so
`youtube_stats.<name>` keeps working.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable
from datetime import date
from typing import TypeVar

from ..config import PROJECT_ROOT
from ..youtube.analytics import (
    CACHE,
    AnalyticsClient,
    GoogleAnalyticsClient,
    Snapshot,
    SnapshotCache,
    YouTubeError,
    YouTubeNotConnected,
    YouTubeUnreachable,
    aiohttp_get,
    write_insights,
    write_report,
)
from ..youtube.signin import STATS_SCOPES, token_source
from . import Skill, SkillContext
from ._youtube_stats_spoken import (  # noqa: F401  (the moved spoken text, re-exported)
    SAID_BOTH_MET,
    SAID_NO_DATA,
    SAID_NO_DATA_REPORT,
    SAID_NO_SHORTS,
    SAID_NO_VIEWS,
    SAID_NOT_CONNECTED,
    SAID_REPORT_FAILED,
    SAID_REPORT_SAVED,
    SAID_STILL_NOT_CONNECTED,
    SAID_UNREACHABLE,
    _grouped,
    _shorts_progress,
    clean_title,
    spoken_best,
    spoken_count,
    spoken_status,
    subs_text,
    views_text,
)

log = logging.getLogger(__name__)

FETCH_TIMEOUT = 8.0  # well inside the 30 s skill timeout: a slow YouTube gets its own line within 10 s (#1401)
REPORT_FOLDER = PROJECT_ROOT / "dilshans-requests" / "earning" / "youtube"
INSIGHTS_FILE = PROJECT_ROOT / "data" / "youtube" / "insights.json"  # data/ is git-ignored

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|tell me|now)\b")
_STATUS = re.compile(
    r"how(?:s| is) (?:(?:my|the|our) )?(?:youtube channel|channel|youtube) doing"
    r"|(?:youtube|channel) (?:stats|numbers)"
)
_BEST = re.compile(
    r"(?:which|what) short did best(?: this week)?"
    r"|what was my best short(?: this week)?"
    r"|(?:my )?best short(?: this week)?"
    r"|top short this week"
)
_REPORT = re.compile(r"(?:make|write|create)(?: me)? (?:the|a|my) (?:youtube|channel) report")


def today() -> date:
    """The local date the stats window ends on. Tests patch this so a run crossing midnight can't split it (#885)."""
    return date.today()


def plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", re.sub(r"['’]", "", text.lower()))
    return " ".join(_FILLER.sub(" ", t).split())


T = TypeVar("T")


async def within_fetch_timeout(work: Awaitable[T], background: set[asyncio.Task]) -> T:
    """`work`, waited on for at most `FETCH_TIMEOUT` (then `asyncio.TimeoutError`). A slow fetch is not cancelled:
    it carries on in `background` and fills the cache, so the next ask gets the numbers (#1401)."""
    task = asyncio.ensure_future(work)
    background.add(task)
    task.add_done_callback(lambda t: _forget(background, t))
    return await asyncio.wait_for(asyncio.shield(task), FETCH_TIMEOUT)


def _forget(background: set[asyncio.Task], task: asyncio.Task) -> None:
    background.discard(task)
    if not task.cancelled():
        task.exception()  # a failure after the wait gave up: the next ask fetches again and says what it finds


def no_data(snap: Snapshot) -> bool:
    """YouTube answered with nothing at all: no signed-in channel and not one number. Every figure in such a snapshot
    stands in for a missing field, so none is said aloud (#1401). A real channel with real zeros is not this."""
    p = snap.progress
    return (not snap.channel_id and not snap.shorts and p.subscribers.value == 0 and p.shorts_views.value == 0
            and not any(d.views or d.shorts_views or d.subs_gained or d.subs_lost for d in snap.days))


# ---- the skill ----

youtube_token = token_source(STATS_SCOPES)  # the sign-in of #840


class YouTubeStatsSkill(Skill):
    name = "youtube_stats"

    def __init__(self) -> None:
        self.client: AnalyticsClient = GoogleAnalyticsClient(youtube_token, get=aiohttp_get)
        self.report_folder = REPORT_FOLDER
        self.insights_file = INSIGHTS_FILE
        self.cache: SnapshotCache = CACHE  # shared with the channels round-up
        self._said_not_connected = False
        self._insights_for: float | None = None  # fetched_at of the snapshot whose insights are on disk
        self._background: set[asyncio.Task] = set()  # fetches still running after FETCH_TIMEOUT

    def match(self, text: str) -> str | None:
        t = plain(text)
        if _STATUS.fullmatch(t):
            return "status"
        if _BEST.fullmatch(t):
            return "best"
        if _REPORT.fullmatch(t):
            return "report"
        return None

    async def _snapshot(self) -> Snapshot:
        snap, _ = await self.cache.get(self.client, today())
        # Not "fetched just now": the round-up may have fetched this snapshot and never writes the file.
        if snap.fetched_at != self._insights_for:
            try:
                await asyncio.to_thread(write_insights, snap.shorts, self.insights_file, snap.today,
                                      snap.channel_id)
                self._insights_for = snap.fetched_at
            except OSError:
                log.warning("youtube_stats: could not write the insights file")
        return snap

    async def run(self, ctx: SkillContext, request: str) -> str:
        started = time.monotonic()
        outcome = "ok"
        try:
            snap = await within_fetch_timeout(self._snapshot(), self._background)
            if no_data(snap):
                outcome = "empty"
                return SAID_NO_DATA_REPORT if request == "report" else SAID_NO_DATA
            if request == "status":
                return spoken_status(snap)
            if request == "best":
                return spoken_best(snap.shorts)
            try:
                await asyncio.to_thread(write_report, snap, self.report_folder)
            except OSError:
                outcome = "OSError"
                return SAID_REPORT_FAILED
            return SAID_REPORT_SAVED
        except YouTubeNotConnected:
            outcome = "YouTubeNotConnected"
            line = SAID_STILL_NOT_CONNECTED if self._said_not_connected else SAID_NOT_CONNECTED
            self._said_not_connected = True
            return line
        except (YouTubeUnreachable, YouTubeError, asyncio.TimeoutError):
            outcome = "YouTubeUnreachable"
            return SAID_UNREACHABLE
        finally:
            log.info("youtube_stats: %s %s in %d ms", request, outcome, (time.monotonic() - started) * 1000)
