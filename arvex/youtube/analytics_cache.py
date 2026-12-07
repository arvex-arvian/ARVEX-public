"""The shared snapshot cache and this week's best and worst Shorts (#848, #1118), split out of `analytics.py`
(#1767). `from arvex.youtube.analytics import X` still works for every name here."""

from __future__ import annotations

import asyncio
import dataclasses
import time
from datetime import date, timedelta
from pathlib import Path

from .analytics_numbers import build_snapshot, rank_shorts, week_range
from .analytics_report import Insights, read_insights, write_insights
from .analytics_types import AnalyticsClient, Snapshot

CACHE_SECONDS = 600.0


async def fetch_snapshot(client: AnalyticsClient, today: date) -> Snapshot:
    """Three calls at once: 90 days of daily numbers, this week's Shorts, the subscriber total."""
    start, end = week_range(today)
    daily, shorts, (channel_id, subs) = await asyncio.gather(
        client.fetch_daily(today - timedelta(days=90), end), client.fetch_per_video(start, end),
        client.signed_in())
    return build_snapshot(daily, shorts, subs, today, channel_id=channel_id)


class SnapshotCache:
    """The last snapshot for `CACHE_SECONDS`, shared by the skills that read it so a second question makes no
    second fetch. One lock, so two questions at once fetch once."""

    def __init__(self) -> None:
        self._snap: Snapshot | None = None
        self._lock = asyncio.Lock()

    def clear(self) -> None:
        self._snap = None

    def peek(self) -> Snapshot | None:
        """The cached snapshot when it is under `CACHE_SECONDS` old, else None. Makes no call."""
        if self._snap and time.monotonic() - self._snap.fetched_at < CACHE_SECONDS:
            return self._snap
        return None

    async def get(self, client: AnalyticsClient, today: date) -> tuple[Snapshot, bool]:
        """(the snapshot, whether it was fetched just now)."""
        async with self._lock:
            if self._snap and time.monotonic() - self._snap.fetched_at < CACHE_SECONDS:
                return self._snap, False
            self._snap = dataclasses.replace(await fetch_snapshot(client, today), fetched_at=time.monotonic())
            return self._snap, True


CACHE = SnapshotCache()

INSIGHTS_MAX_AGE = 24 * 3600.0  # a younger insights.json is used as it is: no network


async def recent_shorts(client: AnalyticsClient, cache: SnapshotCache, insights_path: Path, today: date) -> Insights:
    """This week's best and worst Shorts for the signed-in channel, from the cheapest place that has them: the
    10-minute snapshot cache, then an insights file under 24 hours old, then one fetch (which also rewrites the
    file). Raises `YouTubeError` subclasses when the fetch fails."""
    snap = cache.peek()
    if snap is None:
        try:
            fresh = time.time() - insights_path.stat().st_mtime < INSIGHTS_MAX_AGE
        except OSError:
            fresh = False
        if fresh and (stored := read_insights(insights_path)) is not None and stored.channel_id:
            return stored
        snap, _ = await cache.get(client, today)
        try:
            await asyncio.to_thread(write_insights, snap.shorts, insights_path, snap.today, snap.channel_id)
        except OSError:
            pass  # the file is only a shortcut
    best, worst = rank_shorts(snap.shorts)
    return Insights(snap.today, snap.channel_id, best, worst)
