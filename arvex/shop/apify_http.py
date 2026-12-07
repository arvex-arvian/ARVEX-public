"""The Apify client (#1073), moved out of `apify.py` (#2065) so that it is the only shop file with a network
import: tests/test_shop.py proves the rest of the shop code offline, and exempts this file by name. Read-only:
one GET, the token in an `Authorization` header, never in a URL; only the exception type and HTTP status are
logged. Nothing calls it since #1250 (the skill reads the Analytics export); `apify.py` re-exports it.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable

import aiohttp

from .apify_model import (
    _YM,
    API_URL,
    TIMEOUT,
    EarningsUnavailable,
    MonthEarnings,
    NoEarningsApi,
    NotConnected,
    parse_month,
)

log = logging.getLogger("arvex.shop.apify")  # the name its lines had before the move


class HttpApify:
    """GET `API_URL` for one month. The only network code for Apify: one method, one verb."""

    def __init__(self, token: str, session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 timeout: float = TIMEOUT, today: Callable[[], dt.date] = dt.date.today) -> None:
        if not token:
            raise NotConnected("no token")
        self._token = token
        self._timeout = timeout
        self._today = today
        self._session_factory = session_factory or (
            lambda: aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)))

    async def month(self, ym: str) -> MonthEarnings:
        if not _YM.fullmatch(ym):
            raise ValueError(f"not a month: {ym!r}")
        try:
            return await asyncio.wait_for(self._fetch(ym), self._timeout)
        except EarningsUnavailable:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Only the type: library messages can carry the URL or headers.
            log.warning("Apify earnings check failed (%s)", type(exc).__name__)
            raise EarningsUnavailable("Apify did not answer") from None

    async def _fetch(self, ym: str) -> MonthEarnings:
        headers = {"Authorization": f"Bearer {self._token}"}
        async with self._session_factory() as session:
            async with session.get(API_URL, params={"date": f"{ym}-01"}, headers=headers) as response:
                if response.status != 200:
                    log.warning("Apify earnings check failed (HTTP %s)", response.status)
                    if response.status == 404:
                        raise NoEarningsApi("Apify has no such call")
                    raise EarningsUnavailable("Apify refused")
                data = await response.json()
        return parse_month(data, ym, self._today())
