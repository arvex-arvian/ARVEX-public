"""Shop sales: the fees, the `Sale` and `Buyer` records and the shop client protocol, moved out of `sales.py`
(#1744). No network, no disk.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field, fields
from typing import Protocol

# The ONE place fees live: (rate, flat cents). Own link: 10% + 50 cents; Gumroad Discover: 30%.
# Source: docs/design/digital-products.md §5 (not yet checked against gumroad.com/pricing).
# Leanpub pays an 80% royalty; used only when a purchase comes without Leanpub's own royalty figure.
# Source: https://help.leanpub.com/en/articles/3688537-how-much-does-leanpub-cost-for-authors-to-use
# Payhip: 5% on the Free plan (Plus 2%, Pro 0%), no flat fee; Stripe/PayPal processing is not taken off.
# Source: payhip.com/pricing, as given in the #1084 design comment (not re-checked live).
FEES = {"own": (0.10, 50), "discover": (0.30, 0), "leanpub": (0.20, 0), "payhip": (0.05, 0)}

API_URL = "https://api.gumroad.com/v2/sales"
SYNC_TIMEOUT = 2.0  # seconds for all pages together; then the ledger answers
MAX_PAGES = 5
MIN_SYNC_GAP = 60.0  # seconds: asking twice in a minute does not sync twice
LEDGER = "sales.jsonl"
SYNC_FILE = "sales-sync.json"
GUMROAD, LEANPUB, PAYHIP = "gumroad", "leanpub", "payhip"
SHOPS = {GUMROAD: "Gumroad", LEANPUB: "Leanpub", PAYHIP: "Payhip"}  # spoken names, in the order replies name them

LEANPUB_HOST = "https://leanpub.com"  # hard-coded: the slug is only ever one path segment on it
LEANPUB_PAGE = 50  # purchases per page; a shorter page is the last one
SLUG = re.compile(r"[a-z0-9-]{1,80}")
# Price fields tried when a purchase has no `author_royalties`. They are not in Leanpub's documented example:
# check them against the first real response.
LEANPUB_PRICE_FIELDS = ("price", "purchase_price", "amount_paid")
# The date of an undated Leanpub purchase found by the first sync: the back catalogue, sold before ARVEX was
# watching. It counts as known, but never as today's, this month's or the best seller's.
BEFORE_LEDGER = "0001-01-01"


class SalesUnavailable(Exception):
    """A shop could not be reached or answered badly."""


class NotConnected(SalesUnavailable):
    """No shop connected (no `GUMROAD_ACCESS_TOKEN`, and for sales no Leanpub key and slug either)."""


@dataclass(frozen=True)
class Sale:
    """Exactly what goes to disk: no email, no name, no order note."""

    id: str
    date: str  # local date, YYYY-MM-DD
    product_id: str
    product: str  # product name, for "best-selling"
    price_cents: int
    fee_cents: int
    net_cents: int
    discover: bool = False
    source: str = GUMROAD  # "gumroad", "leanpub" or "payhip"; old lines have none and are Gumroad's


_FIELDS = frozenset(f.name for f in fields(Sale))


@dataclass
class Buyer:
    """Memory only, for one command. Never written to disk or logged."""

    sale_id: str
    product_id: str
    product: str = ""
    email: str = field(default="", repr=False)


class Sales(Protocol):
    source: str  # "gumroad" or "leanpub"

    async def sales(self, after: dt.date, known: frozenset[str] = frozenset(),
                    first: bool = False) -> tuple[list[Sale], list[Buyer]]:
        """Sales since `after` (GET only). For a shop with no date filter, `known` holds the ids the ledger
        already has for it and `first` says it has never synced. Raises SalesUnavailable."""
        ...


Gumroad = Sales  # the #865 name


def valid_slug(slug: str) -> bool:
    """A Leanpub book slug that can only be one path segment. Anything else means Leanpub isn't connected."""
    return bool(SLUG.fullmatch(slug))


def fee_cents(price_cents: int, discover: bool = False, kind: str | None = None) -> int:
    rate, flat = FEES[kind or ("discover" if discover else "own")]
    return min(price_cents, round(price_cents * rate) + flat)


def make_sale(id: str, date: str, product_id: str, product: str, price_cents: int, discover: bool = False,
              source: str = GUMROAD) -> Sale:
    fee = fee_cents(price_cents, discover, source if source in (LEANPUB, PAYHIP) else None)
    return Sale(id, date, product_id, product, price_cents, fee, price_cents - fee, discover, source)


def only(sales: list[Sale], source: str | None) -> list[Sale]:
    """The sales from one shop, or all of them for None."""
    return list(sales) if source is None else [s for s in sales if s.source == source]
