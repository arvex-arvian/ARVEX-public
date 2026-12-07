"""YouTube Shorts ideas, split out of youtube_ideas.py (#1745): the skill's setup, matching, pick and skip, and
suggesting, as a mixin of YoutubeIdeasSkill."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

from ..youtube import channels
from ..youtube.analytics import CACHE, GoogleAnalyticsClient, aiohttp_get, recent_shorts
from . import SkillContext, env_bool, env_str
from . import youtube_stats as ys
from .youtube_ideas_feeds import changelog_source, feed_urls, rss_source
from .youtube_ideas_prompt import _say_list
from .youtube_ideas_store import Generate, IdeaSource, IdeaStore, Seed, StatsFetch
from .youtube_ideas_words import (
    _NEXT_IDEAS,
    _NEXT_WHO,
    _PICK,
    _SKIP_N,
    _SKIP_THAT,
    _SUGGEST,
    DEFAULT_NICHE,
    FILLERS,
    IDEAS_FROM_STATS,
    IDEAS_FROM_STATS_ALL,
    IDEAS_FROM_STATS_ONE,
    IDEAS_HEAD_CHANNEL,
    IDEAS_PATH,
    NO_LIST,
    NONE_NEW,
    NOT_SAVED,
    NOT_SAVED_LIST,
    NOTHING_TO_SKIP,
    SKIPPED,
    SKIPPED_ALREADY,
    UNAVAILABLE,
    WANT,
    WHICH_ONE,
    _number,
    _plain,
    _say_number,
    log,
)


class IdeasChatMixin:
    def __init__(self, sources: list[IdeaSource] | None = None, generate: Generate | None = None,
                 path: Path | None = None, stats: StatsFetch | None = None) -> None:
        self.sources = sources
        self.generate = generate
        self.stats = stats  # None: the ideas do not use this week's results
        self.path = path or IDEAS_PATH
        self.niche = DEFAULT_NICHE
        self._lock = asyncio.Lock()
        self._filler = 0
        self._background: set[asyncio.Task] = set()

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_YT_IDEAS", True):
            return False
        self.niche = env_str("ARVEX_YT_NICHE", DEFAULT_NICHE)
        if self.stats is None and env_bool("ARVEX_YT_IDEAS_STATS", True):
            client = GoogleAnalyticsClient(ys.youtube_token, get=aiohttp_get)
            self.stats = lambda: recent_shorts(client, CACHE, ys.INSIGHTS_FILE, ys.today())
        if self.sources is None:
            self.sources = [changelog_source]
            feeds = feed_urls(env_str("ARVEX_YT_FEEDS", ""))
            if feeds:
                self.sources.append(rss_source(feeds))
        return True

    def match(self, text: str):
        t = _plain(text)
        if _SUGGEST.fullmatch(t) or _NEXT_IDEAS.fullmatch(t):
            return ("suggest", None)
        if m := _NEXT_WHO.fullmatch(t):
            who, other = m.group("who"), m.group("for")
            if who in ("i", "we") and other is None:
                return ("suggest", None)
            if who not in ("i", "we") and other is not None:
                return None
            channel = channels.find(other or who)
            return ("suggest", channel.id) if channel else None
        if m := _PICK.fullmatch(t):
            return ("pick", _number(m.group(1)))
        if m := _SKIP_N.fullmatch(t):
            return ("skip", _number(m.group(1)))
        if _SKIP_THAT.fullmatch(t):
            return ("skip", None)
        return None

    async def run(self, ctx: SkillContext, request) -> str | AsyncIterator[str]:
        action, n = request
        if action == "suggest":
            return self._suggest(ctx, n)
        async with self._lock:
            return await asyncio.to_thread(self._change, action, n)

    # --- pick and skip ---

    def _change(self, action: str, n: int | None) -> str:
        store = IdeaStore(self.path)
        store.load()
        if action == "skip" and n is None:
            if store.last_touched:
                target = store.last_touched
            elif len(store.last_list) == 1:
                target = store.last_list[0]
            elif store.last_list:
                return WHICH_ONE
            else:
                return NOTHING_TO_SKIP
        else:
            if not store.last_list:
                return NO_LIST
            assert n is not None
            if not 1 <= n <= len(store.last_list):
                return f"There's no idea {_say_number(n)}. The last list had {_say_number(len(store.last_list))}."
            target = store.last_list[n - 1]
        idea = store.get(target)
        if idea is None:
            return NO_LIST
        try:
            if action == "pick":
                if idea.status == "skipped":
                    return SKIPPED_ALREADY
                if idea.status != "new":
                    return f"That one's already {idea.status}: {idea.title}."
                store.set_status(idea.id, "picked")
                return f"Going with idea {_say_number(n or 0)}: {idea.title}."
            store.set_status(idea.id, "skipped")
            return SKIPPED
        except OSError as exc:
            log.warning("Could not save the Shorts ideas (%s)", type(exc).__name__)
            return NOT_SAVED

    async def _suggest(self, ctx: SkillContext, channel_id: str | None = None) -> AsyncIterator[str]:
        channel = channels.by_id(channel_id)
        generate = self.generate or self._brain_generate(ctx)
        self._filler = (self._filler + 1) % len(FILLERS)
        yield FILLERS[self._filler]
        if generate is None:
            yield UNAVAILABLE
            return
        async with self._lock:
            try:
                store = IdeaStore(self.path)
                await asyncio.to_thread(store.load)
                seeds, stats = await asyncio.gather(self._gather_seeds(), self._stats(channel))
                seeds = seeds + [Seed(t, "stats") for t in stats.well]
                niche = f"{self.niche}, for {channel.character}" if channel else self.niche
                found = await self._generate(generate, store, seeds, stats.poorly, niche)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Could not make Shorts ideas (%s)", type(exc).__name__)
                yield UNAVAILABLE
                return
            if not found:
                yield NONE_NEW
                return
            saved = True
            try:
                added = await asyncio.to_thread(store.add, found)
            except OSError as exc:
                log.warning("Could not save the Shorts ideas (%s)", type(exc).__name__)
                saved = False
                added = found
        titles = [i.title for i in added]
        from_stats = sum(1 for i in added if i.source == "stats")
        if from_stats == 0:
            note = ""
        elif from_stats == 1:
            note = IDEAS_FROM_STATS_ONE
        elif from_stats == len(titles):
            note = IDEAS_FROM_STATS_ALL
        else:
            note = IDEAS_FROM_STATS.format(count=_say_number(from_stats).capitalize())
        if len(titles) >= WANT:
            head = IDEAS_HEAD_CHANNEL.format(name=channel.name) if channel else "Five ideas."
            line = f"{head} {note} {_say_list(titles)} Say use idea and a number, or skip one."
        else:
            few = "one new one" if len(titles) == 1 else f"{_say_number(len(titles))} new ones"
            line = f"I only found {few}. {note} {_say_list(titles)} Say use idea and a number."
        line = " ".join(f"{stats.notice} {line}".split())  # the other-channel line wins: Stats carries only one
        yield line + ("" if saved else " " + NOT_SAVED_LIST)
