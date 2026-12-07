"""YouTube weekly numbers and Partner Program progress (#848).

A small client interface (`AnalyticsClient`), the real Google client behind it, and pure functions that
do the numbers. No voice code lives here. The only hosts called are `youtubeanalytics.googleapis.com` and
`www.googleapis.com/youtube/v3/` (read-only); the token is sent only as an `Authorization` header and is
never logged, spoken or written to a report.

`data/youtube/insights.json` (written by `write_insights`, read by #841, which must cope with it missing):

    {"version": 1, "generated": "2026-10-27", "channel_id": "UC...",
     "period": {"start": "2026-10-20", "end": "2026-10-26"},
     "best":  [{"video_id": "...", "title": "...", "views": 1234, "avg_view_seconds": 21.5,
                "avg_view_percent": 82.0}],
     "worst": [{... same shape ...}]}

`best` is the top 3 Shorts of the week and `worst` the bottom 3, worst first (views, then average view length).
Older files have no `channel_id` or `avg_view_percent`; `read_insights` fills in "" and 0.0 for them.

The real client lives here; the rest was split out (#1767) into `analytics_types` (errors, data shapes),
`analytics_numbers` (pure functions), `analytics_report` (the insights file and the report) and `analytics_cache`
(the snapshot cache). Every name that moved is imported back, so `from arvex.youtube.analytics import X` works.
"""

from __future__ import annotations

import asyncio
from datetime import date

from ..vault.types import SecretStr
from .analytics_cache import (  # noqa: F401
    CACHE,
    CACHE_SECONDS,
    INSIGHTS_MAX_AGE,
    SnapshotCache,
    fetch_snapshot,
    recent_shorts,
)
from .analytics_numbers import (  # noqa: F401
    _bar,
    build_snapshot,
    partner_progress,
    rank_shorts,
    shorts_views_90d,
    week_range,
    week_summary,
)
from .analytics_report import (  # noqa: F401
    Insights,
    _atomic_write,
    _chart,
    _md_title,
    _pct,
    _progress_bar,
    _short_from_row,
    _shorts_rows,
    read_insights,
    write_insights,
    write_report,
)
from .analytics_types import (  # noqa: F401
    SHORTS_VIEWS_TARGET,
    SUBS_TARGET,
    AnalyticsClient,
    Bar,
    DayStats,
    Get,
    Progress,
    ShortStats,
    Snapshot,
    TokenSource,
    WeekSummary,
    YouTubeError,
    YouTubeNotConnected,
    YouTubeUnreachable,
)

ALLOWED_PREFIXES = (
    "https://youtubeanalytics.googleapis.com/",
    "https://www.googleapis.com/youtube/v3/",
)
ANALYTICS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
CALL_TIMEOUT = 10.0  # seconds per API call


# ---- the real client ----

class GoogleAnalyticsClient:
    """Calls Google's read-only YouTube APIs with a token from `token()`. `get` is aiohttp in production."""

    def __init__(self, token: TokenSource, *, get: Get) -> None:
        self._token = token
        self._get = get

    async def _call(self, url: str, params: dict[str, str]) -> dict:
        if not url.startswith(ALLOWED_PREFIXES):
            raise YouTubeError("blocked host")
        token = await self._token()
        try:
            status, data = await asyncio.wait_for(self._get(url, params, token), CALL_TIMEOUT)
        except YouTubeError:
            raise
        except (asyncio.TimeoutError, OSError):
            raise YouTubeUnreachable("YouTube did not answer") from None
        except Exception:  # an HTTP library error: its text may hold the URL
            raise YouTubeUnreachable("YouTube call failed") from None
        if status == 401:
            raise YouTubeNotConnected("YouTube sign-in is not valid")
        if status != 200 or not isinstance(data, dict):
            raise YouTubeUnreachable("YouTube returned an error")
        return data

    async def _report(self, start: date, end: date, metrics: str, dimensions: str, **extra: str) -> list[list]:
        params = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat(),
                  "metrics": metrics, "dimensions": dimensions, **extra}
        return (await self._call(ANALYTICS_URL, params)).get("rows") or []

    async def fetch_daily(self, start: date, end: date) -> list[DayStats]:
        all_rows, shorts_rows = await asyncio.gather(
            self._report(start, end, "views,estimatedMinutesWatched,subscribersGained,subscribersLost", "day",
                         sort="day"),
            self._report(start, end, "views", "day,creatorContentType", sort="day"))
        try:
            shorts: dict[str, int] = {}
            for day, kind, views in shorts_rows:
                if kind == "SHORTS":
                    shorts[day] = shorts.get(day, 0) + int(views)
            return [DayStats(date.fromisoformat(r[0]), int(r[1]), shorts.get(r[0], 0), float(r[2]), int(r[3]),
                             int(r[4])) for r in all_rows]
        except (ValueError, TypeError, IndexError):
            raise YouTubeUnreachable("unexpected analytics rows") from None

    async def fetch_per_video(self, start: date, end: date) -> list[ShortStats]:
        rows = await self._report(start, end, "views,averageViewDuration,averageViewPercentage", "video",
                                  sort="-views", maxResults="50", filters="creatorContentType==SHORTS")
        if not rows:
            return []
        data = await self._call(VIDEOS_URL, {"part": "snippet", "id": ",".join(str(r[0]) for r in rows)})
        titles = {item.get("id"): str((item.get("snippet") or {}).get("title") or "")
                  for item in data.get("items") or []}
        try:
            return [ShortStats(str(r[0]), titles.get(str(r[0]), ""), int(r[1]), float(r[2]), float(r[3]))
                    for r in rows]
        except (ValueError, TypeError, IndexError):
            raise YouTubeUnreachable("unexpected analytics rows") from None

    async def signed_in(self) -> tuple[str, int]:
        data = await self._call(CHANNELS_URL, {"part": "id,statistics", "mine": "true"})
        items = data.get("items") or []
        item = items[0] if items else {}
        return str(item.get("id") or ""), int((item.get("statistics") or {}).get("subscriberCount") or 0)

    async def subscriber_count(self) -> int:
        return (await self.signed_in())[1]


async def aiohttp_get(url: str, params: dict[str, str], token: SecretStr) -> tuple[int, dict]:
    """The production `Get`: one GET with the token in the Authorization header only."""
    import aiohttp

    headers = {"Authorization": f"Bearer {token.get_secret_value()}"}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=CALL_TIMEOUT)) as session:
        async with session.get(url, params=params, headers=headers) as resp:
            try:
                return resp.status, await resp.json(content_type=None)
            except ValueError:
                return resp.status, {}
