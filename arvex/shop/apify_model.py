"""Apify earnings: the month record, months and money, and reading Apify's answer, moved out of `apify.py`
(#1744). An answer that doesn't match fails closed as `EarningsUnavailable`, never as a wrong amount.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass
from typing import Protocol

API_URL = "https://api.apify.com/v2/users/me/earnings/monthly"  # see the module docstring: not yet confirmed
COMMISSION = 0.20  # Apify keeps 20% of what a paid Actor makes (docs.apify.com/platform/actors/publishing/monetize)
PAYOUT_DAY = 14  # the payout invoice for a month comes on the 14th of the next month; before it, numbers can move
TIMEOUT = 2.0  # seconds for the one GET; then the cached value answers
FRESH_SECONDS = 3600.0  # a value fetched under an hour ago is not fetched again
CACHE_FILE = "apify.json"  # in data/earning/
KEEP_MONTHS = 24
_YM = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")


class EarningsUnavailable(Exception):
    """Apify could not be reached or answered badly."""


class NotConnected(EarningsUnavailable):
    """No source to read: no export saved in `data/earning/apify/` (or, for `HttpApify`, no `APIFY_TOKEN`)."""


class NoEarningsApi(EarningsUnavailable):
    """Apify answered 404: `API_URL` is not a call it has (the endpoint is unconfirmed, see the module docstring).
    Not an outage, so the monthly check treats it as "not built yet" rather than a failure."""


@dataclass(frozen=True)
class MonthEarnings:
    ym: str  # "2026-10", the local calendar month
    net_cents: int  # revenue, less Apify's commission and the platform cost, in US cents
    final: bool  # False until the payout invoice (the 14th of the next month)


class ApifyEarnings(Protocol):
    async def month(self, ym: str) -> MonthEarnings:
        """One month's earnings (GET only). Raises EarningsUnavailable."""
        ...


# ---------------------------------------------------------------- months and money


def month_of(day: dt.date) -> str:
    return day.strftime("%Y-%m")


def shift_month(ym: str, by: int) -> str:
    """`ym` moved `by` months: shift_month("2026-01", -1) is "2025-12"."""
    year, month = int(ym[:4]), int(ym[5:7])
    index = year * 12 + (month - 1) + by
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_name(ym: str) -> str:
    return dt.date(int(ym[:4]), int(ym[5:7]), 1).strftime("%B")


def is_final(ym: str, today: dt.date) -> bool:
    """Whether the payout invoice for `ym` is out: the 14th of the month after it has come."""
    after = shift_month(ym, 1)
    return today >= dt.date(int(after[:4]), int(after[5:7]), PAYOUT_DAY)


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


# ---------------------------------------------------------------- reading Apify's answer


def _usd(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or value < 0:
        return None
    return float(value)


def parse_month(data: object, ym: str, today: dt.date) -> MonthEarnings:
    """Apify's JSON for one month, or EarningsUnavailable if it isn't the shape we expect. Nothing is guessed:
    a missing or odd number is "unavailable", never zero."""
    body = data.get("data") if isinstance(data, dict) else None
    if not isinstance(body, dict):
        raise EarningsUnavailable("Apify answered with an unknown shape")
    month = body.get("month")
    if month is not None and (not isinstance(month, str) or month[:7] != ym):
        raise EarningsUnavailable("Apify answered for another month")
    revenue = _usd(body.get("revenueUsd"))
    cost = _usd(body.get("platformCostUsd", 0))
    if revenue is None or cost is None:
        raise EarningsUnavailable("Apify answered without usable numbers")
    return net_month(ym, revenue, cost, today)


def net_month(ym: str, revenue_usd: float, cost_usd: float, today: dt.date) -> MonthEarnings:
    """What Dilshan keeps of `ym`: the revenue less Apify's commission and the platform cost, and if it's final."""
    net = round((revenue_usd * (1 - COMMISSION) - cost_usd) * 100)
    return MonthEarnings(ym, net, is_final(ym, today))
