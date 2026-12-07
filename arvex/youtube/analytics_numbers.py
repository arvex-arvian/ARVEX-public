"""The pure number functions of the YouTube analytics (#848), split out of `analytics.py` (#1767).
`from arvex.youtube.analytics import X` still works for every name here."""

from __future__ import annotations

from datetime import date, timedelta

from .analytics_types import (
    SHORTS_VIEWS_TARGET,
    SUBS_TARGET,
    Bar,
    DayStats,
    Progress,
    ShortStats,
    Snapshot,
    WeekSummary,
)

# ---- pure functions ----

def week_range(today: date) -> tuple[date, date]:
    """The 7 days ending yesterday."""
    return today - timedelta(days=7), today - timedelta(days=1)


def week_summary(days: list[DayStats], today: date) -> WeekSummary:
    start, end = week_range(today)
    week = [d for d in days if start <= d.day <= end]
    views = sum(d.views for d in week)
    minutes = sum(d.minutes_watched for d in week)
    avg = minutes * 60 / views if views else 0.0
    return WeekSummary(start, end, views, minutes, avg, sum(d.subs_gained - d.subs_lost for d in week))


def shorts_views_90d(days: list[DayStats], today: date) -> int:
    """Shorts views for exactly the 90 days ending yesterday (day 91 is left out)."""
    first, last = today - timedelta(days=90), today - timedelta(days=1)
    return sum(d.shorts_views for d in days if first <= d.day <= last)


def _bar(value: int, target: int) -> Bar:
    value = max(0, value)
    return Bar(value, target, min(100.0, value * 100 / target))


def partner_progress(subs: int, shorts_90d: int) -> Progress:
    return Progress(_bar(subs, SUBS_TARGET), _bar(shorts_90d, SHORTS_VIEWS_TARGET))


def rank_shorts(shorts: list[ShortStats]) -> tuple[list[ShortStats], list[ShortStats]]:
    """Top 3 and bottom 3 (worst first), by views then average view length. Fewer Shorts: what exists."""
    ordered = sorted(shorts, key=lambda s: (-s.views, -s.avg_view_seconds, s.video_id))
    return ordered[:3], list(reversed(ordered))[:3]


def build_snapshot(daily: list[DayStats], shorts: list[ShortStats], subs: int, today: date,
                   fetched_at: float = 0.0, channel_id: str = "") -> Snapshot:
    summary = week_summary(daily, today)
    by_day = {d.day: d for d in daily}
    week = [summary.start + timedelta(days=i) for i in range(7)]
    days = [by_day.get(d) or DayStats(d, 0, 0, 0.0, 0, 0) for d in week]
    return Snapshot(today, summary, partner_progress(subs, shorts_views_90d(daily, today)), days, shorts, fetched_at,
                    channel_id)
