"""'How are my channels doing?' (#1119): one short spoken round-up of Nova, Byte and Revo, or just one of them.

Matched locally with no call to Claude, and no number or title ever reaches Claude. The numbers are the signed-in
channel's, from the same 10-minute cache as `youtube_stats` (one Google sign-in covers one channel, so the other
channels say "not connected yet"). What waits on Dilshan comes from the local week plan and reviews only. The log
records only the command, `ok` or the error type, and the time taken.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime
from datetime import time as clock

from ..youtube import channels, week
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
    rank_shorts,
)
from ..youtube.week import Needs
from . import Skill, SkillContext
from . import youtube_stats as ys
from .youtube_visuals import ROOT as SHORTS_ROOT

log = logging.getLogger(__name__)

SAID_NOT_CONNECTED = "YouTube isn't connected yet."
SAID_NOTHING_NEEDS_YOU = "Nothing needs you."
SAID_NO_NUMBERS = "YouTube has no numbers for this week yet."
TITLE_WORDS = 6  # keeps all three channels under 60 words

_ALL = re.compile(
    r"how (?:are|is) (?:(?:my|the|our) )?channels doing"
    r"|(?:my |the |our )?channels? round ?up"
)
_ONE = re.compile(r"how(?:s| is) (?:(?:my|the|our) )?(\w+?)(?: channel)? doing")


def _shorts(n: int) -> str:
    return f"{n} {'Short' if n == 1 else 'Shorts'}"


def _needs_text(needs: Needs) -> str:
    parts = []
    if needs.waiting:
        parts.append(f"{_shorts(needs.waiting)} {'waits' if needs.waiting == 1 else 'wait'} for your OK.")
    if needs.failed:
        parts.append(f"{_shorts(needs.failed)} failed.")
    return " ".join(parts)


def _stats_text(snap: Snapshot) -> str:
    s = snap.summary
    text = f"{ys.views_text(s.views)} and {ys.subs_text(s.subs_net)}."
    if snap.shorts:
        best = rank_shorts(snap.shorts)[0][0]
        title = ys.clean_title(best.title, TITLE_WORDS)
        if best.views > 0 and title:
            text += f" Best Short: {title}."
    return text


def _chosen(only: str | None) -> list[channels.Channel]:
    return [c for c in channels.CHANNELS if only is None or c.id == only]


def roundup(snap: Snapshot | None, needs: dict[str, Needs], only: str | None = None) -> str:
    """The spoken round-up, channels in `CHANNELS` order. A channel has stats only when it is the signed-in one."""
    sentences: list[str] = []
    anything = False
    for channel in _chosen(only):
        mine = needs.get(channel.id, Needs())
        anything = anything or bool(mine.waiting or mine.failed)
        wanted = channels.youtube_id(channel)
        if snap is not None and wanted and wanted == snap.channel_id:
            sentences.append(f"{channel.name}: {_stats_text(snap)}")
        else:
            sentences.append(f"{channel.name} is not connected yet.")
        if text := _needs_text(mine):
            sentences.append(text)
    if not anything:
        sentences.append(SAID_NOTHING_NEEDS_YOU)
    return " ".join(sentences)


def local_only(needs: dict[str, Needs], only: str | None = None) -> str:
    """What waits on Dilshan, by channel, for when YouTube can't be asked. "" when nothing."""
    return " ".join(f"{c.name}: {text}" for c in _chosen(only) if (text := _needs_text(needs.get(c.id, Needs()))))


class ChannelsRoundupSkill(Skill):
    name = "channels_roundup"

    def __init__(self) -> None:
        self.client: AnalyticsClient = GoogleAnalyticsClient(ys.youtube_token, get=aiohttp_get)
        self.cache: SnapshotCache = CACHE
        self.shorts_root = SHORTS_ROOT
        self._background: set[asyncio.Task] = set()  # fetches still running after ys.FETCH_TIMEOUT

    def match(self, text: str) -> str | None:
        t = ys.plain(text)
        if _ALL.fullmatch(t):
            return "all"
        found = _ONE.fullmatch(t)
        channel = channels.find(found.group(1)) if found else None
        return channel.id if channel else None

    async def _needs(self) -> dict[str, Needs]:
        monday = week.week_of(datetime.combine(ys.today(), clock()))
        return await asyncio.to_thread(week.needs_you, self.shorts_root, monday)

    async def run(self, ctx: SkillContext, request: str) -> str:
        started = time.monotonic()
        outcome = "ok"
        only = None if request == "all" else request
        try:
            try:
                needs = await self._needs()
            except Exception:  # needs_you should not raise; if it does, still read the stats
                log.warning("channels_roundup: could not read the local Shorts")
                needs = {}
            try:
                snap, _ = await ys.within_fetch_timeout(self.cache.get(self.client, ys.today()), self._background)
            except YouTubeNotConnected:
                outcome = "YouTubeNotConnected"
                return " ".join(x for x in (SAID_NOT_CONNECTED, local_only(needs, only)) if x)
            except (YouTubeUnreachable, YouTubeError, asyncio.TimeoutError):
                outcome = "YouTubeUnreachable"
                return " ".join(x for x in (ys.SAID_UNREACHABLE, local_only(needs, only)) if x)
            if ys.no_data(snap):  # signed in, but YouTube had nothing: no channel is "not connected" (#1401)
                outcome = "empty"
                return " ".join((SAID_NO_NUMBERS, local_only(needs, only) or SAID_NOTHING_NEEDS_YOU))
            return roundup(snap, needs, only)
        finally:
            log.info("channels_roundup: %s %s in %d ms", request, outcome, (time.monotonic() - started) * 1000)
