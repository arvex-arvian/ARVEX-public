"""The YouTube analytics errors, data shapes and client interface (#848), split out of `analytics.py` (#1767).
`from arvex.youtube.analytics import X` still works for every name here."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from ..vault.types import SecretStr

SUBS_TARGET = 1_000
SHORTS_VIEWS_TARGET = 10_000_000


class YouTubeError(Exception):
    """Base for YouTube problems. Messages are fixed text: never a URL, body or token."""


class YouTubeNotConnected(YouTubeError):
    """No token, the refresh failed, or a 401."""


class YouTubeUnreachable(YouTubeError):
    """Network, timeout, 5xx or quota."""


@dataclass(frozen=True)
class DayStats:
    day: date
    views: int  # all content
    shorts_views: int
    minutes_watched: float
    subs_gained: int
    subs_lost: int


@dataclass(frozen=True)
class ShortStats:
    video_id: str
    title: str
    views: int
    avg_view_seconds: float
    avg_view_percent: float = 0.0  # averageViewPercentage; can pass 100 when people replay a Short


@dataclass(frozen=True)
class WeekSummary:
    start: date
    end: date
    views: int
    minutes_watched: float
    avg_view_seconds: float  # total watch time / total views, never a mean of daily averages
    subs_net: int


@dataclass(frozen=True)
class Bar:
    value: int
    target: int
    pct: float  # 0 to 100, capped


@dataclass(frozen=True)
class Progress:
    subscribers: Bar
    shorts_views: Bar


@dataclass(frozen=True)
class Snapshot:
    today: date
    summary: WeekSummary
    progress: Progress
    days: list[DayStats]  # the 7 days of the summary, missing days as zeros
    shorts: list[ShortStats]
    fetched_at: float = 0.0
    channel_id: str = ""  # the signed-in channel ("UC..."); "" when unknown


class AnalyticsClient(Protocol):
    async def fetch_daily(self, start: date, end: date) -> list[DayStats]:
        """Inclusive range. Days with no data may be left out (they count as 0)."""
        ...

    async def fetch_per_video(self, start: date, end: date) -> list[ShortStats]:
        """Shorts only, at most 50, most viewed first."""
        ...

    async def signed_in(self) -> tuple[str, int]:
        """(the signed-in channel's id "UC...", its subscriber total)."""
        ...


TokenSource = Callable[[], Awaitable[SecretStr]]
Get = Callable[[str, dict[str, str], SecretStr], Awaitable[tuple[int, dict]]]
