"""Shop sales: turning a Gumroad sale or a Leanpub purchase into a `Sale`, moved out of `sales.py` (#1744).

A Leanpub buyer's email is never read. No network, no disk.
"""

from __future__ import annotations

import datetime as dt
import math

from .sales_model import LEANPUB, LEANPUB_PRICE_FIELDS, Buyer, Sale, fee_cents, make_sale


def _local_date(created_at: str) -> str:
    when = dt.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    if when.tzinfo is not None:
        when = when.astimezone()  # "today" is the date on Dilshan's PC
    return when.date().isoformat()


def parse_sale(raw: object) -> tuple[Sale, Buyer | None] | None:
    """One sale from Gumroad's JSON, or None if it has no usable id, price or date (skipped, not fatal)."""
    if not isinstance(raw, dict):
        return None
    try:
        id = str(raw.get("id") or "").strip()
        price = raw["price"]
        if not id or isinstance(price, bool) or not isinstance(price, int | float) or price < 0:
            return None
        date = _local_date(str(raw["created_at"]))
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    product_id = str(raw.get("product_id") or "")[:64]
    product = " ".join(str(raw.get("product_name") or "").split())[:100]
    sale = make_sale(id[:128], date, product_id, product, int(price), bool(raw.get("was_discover_fee_charged")))
    email = raw.get("email")
    buyer = Buyer(sale.id, product_id, product, email.strip()) if isinstance(email, str) and "@" in email else None
    return sale, buyer


def _amount(value: object) -> float | None:
    """A money figure in dollars from Leanpub's JSON (a number or a numeric string), or None."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        amount = float(value)
    except ValueError:
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def _purchase_id(raw: dict) -> str:
    return str(raw.get("id") or raw.get("purchase_uuid") or "").strip()[:128]


def parse_purchase(raw: object, slug: str, seen_on: str) -> Sale | None:
    """One Leanpub purchase, or None for a free, refunded or unusable record (skipped, not fatal).

    The buyer's email is never read. Leanpub's documented record has no purchase date, only `payable_at` (the
    payout date, never used): a purchase date is used when the record has one, else `seen_on`, the local date
    of the sync that first saw it (BEFORE_LEDGER on the shop's first sync)."""
    if not isinstance(raw, dict):
        return None
    id = _purchase_id(raw)
    if not id or raw.get("free") is True or "refund" in str(raw.get("state") or "").lower():
        return None
    royalty = _amount(raw.get("author_royalties"))
    if royalty is not None:
        price, fee = round(royalty * 100), 0
    else:
        dollars = next((a for a in (_amount(raw.get(k)) for k in LEANPUB_PRICE_FIELDS) if a is not None), None)
        if dollars is None:
            return None
        price = round(dollars * 100)
        fee = fee_cents(price, kind=LEANPUB)
    date = seen_on
    for key in ("purchased_at", "created_at"):
        try:
            date = _local_date(str(raw[key]))
            break
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    return Sale(id, date, f"{LEANPUB}:{slug}", slug.replace("-", " "), price, fee, price - fee, False, LEANPUB)
