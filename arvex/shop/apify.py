"""Apify earnings (#1073): a read-only client, the month cache in `data/earning/apify.json`, and the lines.

Design: the solution-architect's comment on #1073. Like Gumroad (`sales.py`) this is read-only and has no Claude
in it: `HttpApify` only ever calls `session.get`, the token goes in an `Authorization` header and never in a URL
(Apify also accepts `?token=`, which we must not use), and only the exception type and HTTP status are logged.

The endpoint: Apify's public API documents the account's own spending (`/v2/users/me/usage/monthly`) but, as far
as the design could tell, no publisher earnings call. So since #1250 nothing calls `HttpApify`: the skill reads
the Analytics export with `ExportFile` (`apify_export`), and `API_URL` stays a guess until someone confirms a real
endpoint on Dilshan's PC. An answer or export that doesn't match fails closed as `EarningsUnavailable` ("I
couldn't read the Apify export"), never as a wrong amount.

This module holds the fake and re-exports the rest (#1744): the client is in `apify_http` (#2065), the only shop
file allowed a network import (tests/test_shop.py): the record, months, money and parsing
live in `apify_model`, the cache in `apify_cache`, the export reader in `apify_export`. Every name that moved is
imported back, so `from arvex.shop.apify import X` works.
"""

from __future__ import annotations

from .apify_cache import Cached, EarningsCache  # noqa: F401
from .apify_export import EXPORT_DIR, ExportFile, MonthNotInExport, parse_export  # noqa: F401
from .apify_http import HttpApify  # noqa: F401  (the only network code, #2065)
from .apify_model import (  # noqa: F401
    _YM,
    API_URL,
    CACHE_FILE,
    COMMISSION,
    FRESH_SECONDS,
    KEEP_MONTHS,
    PAYOUT_DAY,
    TIMEOUT,
    ApifyEarnings,
    EarningsUnavailable,
    MonthEarnings,
    NoEarningsApi,
    NotConnected,
    _usd,
    is_final,
    money,
    month_name,
    month_of,
    net_month,
    parse_month,
    shift_month,
)


class FakeApify:
    """For tests. `months` is what each month answers; `error` makes every call fail; `calls` records the asks."""

    def __init__(self, months: dict[str, MonthEarnings] | None = None, error: Exception | None = None) -> None:
        self.months = dict(months or {})
        self.error = error
        self.calls: list[str] = []

    async def month(self, ym: str) -> MonthEarnings:
        self.calls.append(ym)
        if self.error:
            raise self.error
        return self.months.get(ym) or MonthEarnings(ym, 0, False)
