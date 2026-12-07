"""Shop sales (#865, Leanpub #1074, Payhip #1084): read-only clients, the ledger in `data/shop/sales.jsonl`,
fees and totals. Payhip sales come from a CSV export (`payhip.py`), not a client.

Design: `docs/design/digital-products.md` §1 and the design comments on #865 and #1074. No speaking and no Claude.

Read-only by rule: `HttpGumroad` and `HttpLeanpub` only ever call `session.get`. Gumroad's token goes in an
`Authorization` header, never in a URL. Leanpub's key goes in a header too; only if Leanpub refuses that does it
go in the `api_key` query parameter its docs use. Either way only the exception type and HTTP status are logged,
and no library error text reaches a log or an exception. A Gumroad buyer's email lives in a `Buyer` for the
length of one command and is never written to disk; a Leanpub buyer's email is never read. A `Sale` is exactly
what goes to disk, with `source` naming the shop (old lines without it are Gumroad's).

This module holds the two HTTP clients (the only network code for sales) and re-exports the rest (#1744): the
records and fees live in `sales_model`, parsing in `sales_parse`, the ledger and totals in `sales_ledger` and the
test fakes in `sales_fakes`. Every name that moved is imported back, so `from arvex.shop.sales import X` works.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable

import aiohttp

from .sales_fakes import FakeGumroad, FakeLeanpub  # noqa: F401
from .sales_ledger import SalesLedger, _shop, best_seller, month, sync_start, today  # noqa: F401
from .sales_model import (  # noqa: F401
    _FIELDS,
    API_URL,
    BEFORE_LEDGER,
    FEES,
    GUMROAD,
    LEANPUB,
    LEANPUB_HOST,
    LEANPUB_PAGE,
    LEANPUB_PRICE_FIELDS,
    LEDGER,
    MAX_PAGES,
    MIN_SYNC_GAP,
    PAYHIP,
    SHOPS,
    SLUG,
    SYNC_FILE,
    SYNC_TIMEOUT,
    Buyer,
    Gumroad,
    NotConnected,
    Sale,
    Sales,
    SalesUnavailable,
    fee_cents,
    make_sale,
    only,
    valid_slug,
)
from .sales_parse import _amount, _local_date, _purchase_id, parse_purchase, parse_sale  # noqa: F401
from .store import ShopStore  # noqa: F401

log = logging.getLogger(__name__)


class HttpGumroad:
    """GET /v2/sales. One method, one verb."""

    source = GUMROAD

    def __init__(self, token: str, session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 timeout: float = SYNC_TIMEOUT) -> None:
        self._token = token
        self._timeout = timeout
        self._session_factory = session_factory or (
            lambda: aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)))

    async def sales(self, after: dt.date, known: frozenset[str] = frozenset(),
                    first: bool = False) -> tuple[list[Sale], list[Buyer]]:
        try:
            return await asyncio.wait_for(self._fetch(after), self._timeout)
        except SalesUnavailable:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Only the type: library messages can carry the URL or headers.
            log.warning("Gumroad sync failed (%s)", type(exc).__name__)
            raise SalesUnavailable("Gumroad did not answer") from None

    async def _fetch(self, after: dt.date) -> tuple[list[Sale], list[Buyer]]:
        sales: list[Sale] = []
        buyers: list[Buyer] = []
        key = ""
        headers = {"Authorization": f"Bearer {self._token}"}
        async with self._session_factory() as session:
            for _ in range(MAX_PAGES):
                params = {"after": after.isoformat()}
                if key:
                    params["page_key"] = key
                async with session.get(API_URL, params=params, headers=headers) as response:
                    if response.status != 200:
                        log.warning("Gumroad sync failed (HTTP %s)", response.status)
                        raise SalesUnavailable("Gumroad refused")
                    data = await response.json()
                if not isinstance(data, dict) or data.get("success") is False:
                    raise SalesUnavailable("Gumroad refused")
                for raw in data.get("sales") or []:
                    parsed = parse_sale(raw)
                    if parsed:
                        sales.append(parsed[0])
                        if parsed[1]:
                            buyers.append(parsed[1])
                key = str(data.get("next_page_key") or "")  # never next_page_url: it could carry anything
                if not key:
                    break
        return sales, buyers


class HttpLeanpub:
    """GET /{slug}/individual_purchases.json: newest first, 50 a page, no date filter. One method, one verb.

    The key goes in an `Authorization` header. Only if Leanpub answers 401 is that request tried once more with
    the `api_key` query parameter, and only once that try succeeds does this client keep using it. A 403 (say,
    no Pro plan) never moves the key into the URL. Redirects are not followed,
    and `raise_for_status()` is never called: its error text holds the full URL, and so the key."""

    source = LEANPUB

    def __init__(self, key: str, slug: str, session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 timeout: float = SYNC_TIMEOUT, clock: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        if not valid_slug(slug):
            raise ValueError("bad Leanpub book slug")
        self._key = key
        self._slug = slug
        self._timeout = timeout
        self._clock = clock
        self._key_in_query = False
        self._session_factory = session_factory or (
            lambda: aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)))

    async def sales(self, after: dt.date, known: frozenset[str] = frozenset(),
                    first: bool = False) -> tuple[list[Sale], list[Buyer]]:
        """New purchases, and no buyers (buyer replies stay Gumroad-only). `after` is not used: no date filter.
        On the `first` sync an undated purchase is the back catalogue: dated BEFORE_LEDGER, not today."""
        try:
            return await asyncio.wait_for(self._fetch(known, first), self._timeout), []
        except SalesUnavailable:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Only the type: library messages can carry the URL, and so the key.
            log.warning("Leanpub sync failed (%s)", type(exc).__name__)
            raise SalesUnavailable("Leanpub did not answer") from None

    async def _fetch(self, known: frozenset[str], first: bool) -> list[Sale]:
        sales: list[Sale] = []
        url = f"{LEANPUB_HOST}/{self._slug}/individual_purchases.json"
        seen_on = BEFORE_LEDGER if first else self._clock().date().isoformat()
        async with self._session_factory() as session:
            for page in range(1, MAX_PAGES + 1):
                data = await self._get(session, url, {"page": str(page)})
                if isinstance(data, dict):
                    data = data.get("data", data.get("purchases"))
                if not isinstance(data, list):
                    log.warning("Leanpub sync failed (unexpected answer)")
                    raise SalesUnavailable("Leanpub answered badly")
                ids = {_purchase_id(raw) for raw in data if isinstance(raw, dict)}
                for raw in data:
                    sale = parse_purchase(raw, self._slug, seen_on)
                    if sale and sale.id not in known:
                        sales.append(sale)
                if len(data) < LEANPUB_PAGE or ids & known:
                    # The last page, or (newest first) it reached what the ledger has. Free and refunded
                    # purchases never reach the ledger, so waiting for a page that is all known reads every page.
                    break
        return sales

    async def _get(self, session: aiohttp.ClientSession, url: str, page: dict[str, str]) -> object:
        in_query = self._key_in_query
        while True:
            if in_query:
                params, headers = {**page, "api_key": self._key}, {}
            else:
                params, headers = page, {"Authorization": f"Bearer {self._key}"}
            async with session.get(url, params=params, headers=headers, allow_redirects=False) as response:
                status = response.status
                if status == 200:
                    data = await response.json()
                    if in_query and not self._key_in_query:
                        self._key_in_query = True  # only now: a wrong key never stays in the URL
                        log.info("Leanpub took the key as a URL parameter, not in the header")
                    return data
            if status == 401 and not in_query:
                in_query = True  # once
                continue
            log.warning("Leanpub sync failed (HTTP %s)", status)  # a 429 too: the ledger answers, no retry
            raise SalesUnavailable("Leanpub refused")
