"""YouTube Shorts ideas (#841): "give me Short ideas", then "use idea two" or "skip that idea".

One Claude call (no tools, no history) turns the niche, the ideas already used and a few seeds from
pluggable sources into five new titles. They are kept in `data/youtube/ideas.json` so a later script or
voiceover step can carry on from the picked one. Design: `docs/design/youtube-ideas.md`.

The code now lives in the youtube_ideas_* modules and the names are imported back here (#1745).
"""

from __future__ import annotations

import asyncio
import json  # noqa: F401
import logging  # noqa: F401
import os  # noqa: F401
import re  # noqa: F401
import time  # noqa: F401
import xml.etree.ElementTree as ET  # noqa: F401
from collections.abc import AsyncIterator, Awaitable, Callable  # noqa: F401
from dataclasses import asdict, dataclass  # noqa: F401
from datetime import date  # noqa: F401
from pathlib import Path  # noqa: F401
from urllib.parse import urlparse  # noqa: F401

import aiohttp  # noqa: F401

from ..config import PROJECT_ROOT  # noqa: F401
from ..tools.base import wrap_untrusted  # noqa: F401
from ..usage import WORK  # noqa: F401
from ..usage import ledger as usage_ledger  # noqa: F401
from ..vault.redact import REDACTOR  # noqa: F401
from ..youtube import channels
from ..youtube.analytics import CACHE, GoogleAnalyticsClient, Insights, aiohttp_get, recent_shorts  # noqa: F401
from . import Skill, SkillContext, env_bool, env_str  # noqa: F401
from . import youtube_stats as ys  # noqa: F401
from .youtube_ideas_chat import IdeasChatMixin
from .youtube_ideas_feeds import (  # noqa: F401
    _seed_title,
    changelog_source,
    feed_urls,
    parse_feed,
    read_changelog,
    rss_source,
)
from .youtube_ideas_make import IdeasMakeMixin
from .youtube_ideas_prompt import (  # noqa: F401
    _say_list,
    build_prompt,
    parse_ideas,
    stats_titles,
)
from .youtube_ideas_store import (  # noqa: F401
    Generate,
    Idea,
    IdeaSource,
    IdeaStore,
    Seed,
    Stats,
    StatsFetch,
)
from .youtube_ideas_words import (  # noqa: F401
    _HOMOPHONE_N,
    _KIND,
    _N,
    _NEXT_IDEAS,
    _NEXT_WHO,
    _NUMBERS,
    _PICK,
    _PLEASE,
    _SKIP_N,
    _SKIP_THAT,
    _SUGGEST,
    _WAKE,
    _WORD_N,
    CHANGELOG_PATH,
    DEFAULT_NICHE,
    FEED_MAX_BYTES,
    FEED_TIMEOUT,
    FILLERS,
    FIRST_CALL_TIMEOUT,
    HOOK_WORDS,
    IDEAS_FROM_STATS,
    IDEAS_FROM_STATS_ALL,
    IDEAS_FROM_STATS_ONE,
    IDEAS_HEAD_CHANNEL,
    IDEAS_PATH,
    MAX_FEEDS,
    MAX_SEEDS,
    MAX_TOKENS,
    NO_LIST,
    NONE_NEW,
    NOT_SAVED,
    NOT_SAVED_LIST,
    NOTHING_TO_SKIP,
    PAST_CHARS,
    PAST_TITLES,
    RETRY_CALL_TIMEOUT,
    SAID_OTHER_CHANNEL,
    SAID_STATS_EMPTY,
    SAID_STATS_SKIPPED,
    SEED_CHARS,
    SKIPPED,
    SKIPPED_ALREADY,
    SOURCES_TIMEOUT,
    STATUSES,
    SYSTEM,
    TITLE_WORDS,
    UNAVAILABLE,
    WANT,
    WHICH_ONE,
    _clip_words,
    _number,
    _plain,
    _say_number,
    key,
    log,
)


class YoutubeIdeasSkill(IdeasChatMixin, IdeasMakeMixin, Skill):
    name = "youtube_ideas"

    # --- suggesting ---

    async def _stats(self, channel: channels.Channel | None) -> Stats:
        """This week's results for `channel` (None: the signed-in one). Never raises; the notice says what went
        wrong. Runs inside the sources' time budget, and a slow fetch carries on in the background so the cache and
        insights file are filled for the next request."""
        if self.stats is None:
            return Stats([], [])
        wanted = channels.youtube_id(channel) if channel else None
        if channel and not wanted:
            return Stats([], [], SAID_OTHER_CHANNEL.format(name=channel.name))
        task = asyncio.ensure_future(self.stats())
        self._background.add(task)
        task.add_done_callback(self._forget)
        try:
            insights = await asyncio.wait_for(asyncio.shield(task), SOURCES_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # YouTubeError, a timeout, anything: the ideas still come, without the numbers
            log.warning("Shorts ideas: no stats (%s)", type(exc).__name__)
            return Stats([], [], SAID_STATS_SKIPPED)
        empty = not insights.best and not insights.worst
        if channel and wanted != insights.channel_id and not (empty and not insights.channel_id):
            return Stats([], [], SAID_OTHER_CHANNEL.format(name=channel.name))
        if empty:  # YouTube answered with no Shorts this week: say so, not "couldn't get" (#1401)
            return Stats([], [], SAID_STATS_EMPTY)
        if not insights.channel_id:
            return Stats([], [], SAID_STATS_SKIPPED)
        return Stats(*stats_titles(insights))

    def _forget(self, task: asyncio.Task) -> None:
        self._background.discard(task)
        if not task.cancelled():
            task.exception()  # a failure after the wait gave up was already logged or does not matter

    async def _gather_seeds(self) -> list[Seed]:
        async def one(source: IdeaSource) -> list[Seed]:
            try:
                return await asyncio.wait_for(source(), SOURCES_TIMEOUT)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("A Shorts ideas source failed (%s)", type(exc).__name__)
                return []

        results = await asyncio.gather(*(one(s) for s in self.sources or []))
        return [s for r in results for s in r]
