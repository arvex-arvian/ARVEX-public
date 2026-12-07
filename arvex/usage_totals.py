"""The ledger's sources, reading it into totals per period, and the public shares line: moved out of `usage.py`
(#1732). `UsageLedger` reads through the `LedgerReader` base class here.

`arvex.usage` imports every name here back, so `from arvex.usage import period_start` still works.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from .usage_prices import _count

if TYPE_CHECKING:
    from .usage import UsageLedger

log = logging.getLogger("arvex.usage")  # moved code keeps logging under its old name

API, MAX, FREE = "api", "max", "free"
SOURCES = (API, MAX, FREE)
CHAT, WORK = "chat", "work"
KINDS = (CHAT, WORK)


@dataclass
class Totals:
    """Totals for one source over a period."""
    calls: int = 0
    cost_usd: float = 0.0
    tokens: int = 0
    seconds: float = 0.0


@dataclass
class Summary:
    """Totals per source since a time, and each source's share of the calls."""
    since: datetime
    sources: dict[str, Totals] = field(default_factory=lambda: {s: Totals() for s in SOURCES})

    @property
    def calls(self) -> int:
        return sum(t.calls for t in self.sources.values())

    def share(self, source: str) -> float:
        """The part of all calls this source made, from 0 to 1."""
        total = self.calls
        return self.sources[source].calls / total if total else 0.0


class LedgerReader:
    def read(self) -> list[dict]:
        """Every readable line, older copy first; a corrupt or half-written line is skipped."""
        entries: list[dict] = []
        for path in (self.old_path, self.path):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(entry, dict) and isinstance(entry.get("time"), str):
                            entries.append(entry)
            except FileNotFoundError:
                continue
            except OSError as exc:
                log.warning("Could not read the usage ledger (%s)", type(exc).__name__)
        return entries

    def summary(self, since: datetime) -> Summary:
        """Totals per source for calls at or after `since` (an aware time)."""
        result = Summary(since=since)
        for entry in self.read():
            try:
                when = datetime.fromisoformat(entry["time"])
                if when.tzinfo is None:
                    when = when.astimezone()
                if when < since:
                    continue
                totals = result.sources[entry["source"]]
                tokens = entry.get("tokens") or {}
                used = sum(_count(v) for v in tokens.values()) if isinstance(tokens, dict) else 0
                cost = float(entry.get("cost_usd") or 0.0)
                seconds = float(entry.get("seconds") or 0.0)
            except (KeyError, TypeError, ValueError):
                continue
            totals.calls += 1
            totals.tokens += used
            totals.cost_usd += max(0.0, cost)
            totals.seconds += max(0.0, seconds)
        return result

    async def summary_since(self, since: datetime) -> Summary:
        return await asyncio.to_thread(self.summary, since)


def period_start(period: str, now: datetime | None = None) -> datetime:
    """The start of "today", "week" (from Monday) or "month", in local time."""
    now = now or datetime.now().astimezone()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "today":
        return day
    if period == "week":
        return day - timedelta(days=day.weekday())
    if period == "month":
        return day.replace(day=1)
    raise ValueError(f"unknown period {period!r}")


PERIODS = ("today", "week", "month")
PERIOD_NAMES = {"today": "today", "week": "this week", "month": "this month"}
SHARE_NAMES = {API: "API", MAX: "Max", FREE: "Free"}


def public_shares(summary: Summary, period: str) -> dict:
    """What may leave the PC: the period and each source's whole-number share of the calls. Never dollars,
    tokens or seconds."""
    if period not in PERIODS:
        raise ValueError(f"unknown period {period!r}")
    return {"period": period, "shares": {s: round(summary.share(s) * 100) for s in SOURCES}}


def shares_line(shares: dict) -> str:
    """"Brain sources today: API 60% · Max 30% · Free 10%", or "no calls yet" when there were none."""
    name = PERIOD_NAMES[shares["period"]]
    if not any(shares["shares"].values()):
        return f"Brain sources {name}: no calls yet"
    parts = " · ".join(f"{SHARE_NAMES[s]} {shares['shares'][s]}%" for s in SOURCES)
    return f"Brain sources {name}: {parts}"


def breakdown(source: UsageLedger, now: datetime | None = None) -> dict:
    """Private numbers for the local /usage page: calls, share, dollars and seconds per source, per period."""
    out: dict = {}
    for period in PERIODS:
        summary = source.summary(period_start(period, now))
        out[period] = {s: {"calls": t.calls, "share": round(summary.share(s) * 100), "cost_usd": round(t.cost_usd, 2),
                           "seconds": round(t.seconds)} for s, t in summary.sources.items()}
    return out
