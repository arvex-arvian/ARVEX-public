"""The short report's window counts (#2374): PRs merged and tickets created between two fixed times.

history.json's `events.pr_merged` and `events.ticket_opened` are {number: ISO time}, rewritten by HQ's refresh every
10 minutes. A file older than daily_summary.HISTORY_FRESH, or a missing or odd key, is unknown (None), never 0.
"""
from __future__ import annotations

from datetime import datetime

FRESH = 3600  # daily_summary.HISTORY_FRESH


def _epoch(at) -> float | None:
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def in_window(history: dict | None, mtime: float | None, key: str, start: float, end: float,
              now: float) -> int | None:
    """How many `events[key]` times fall in [start, end), or None when history.json is missing, stale or odd."""
    events = ((history or {}).get("events") or {}).get(key)
    if not isinstance(events, dict) or mtime is None or not 0 <= now - mtime <= FRESH:
        return None
    return sum(1 for at in events.values() if (t := _epoch(at)) is not None and start <= t < end)
