"""Payhip sales (#1084): read the CSV export Dilshan downloads into `data/shop/imports/`.

Payhip's API has no sales endpoint, so there is no network code here: only the standard `csv` module. Design: the
solution-architect comment on #1084.

Buyer data: the export holds buyer emails, names and addresses. Each row is narrowed at once to the few columns a
`Sale` needs (id, date, price, product, product id, currency, status), so nothing else is kept, written or logged.
Logs carry counts only. ARVEX never copies, moves or deletes the export itself.
"""

from __future__ import annotations

import csv
import datetime as dt
import logging
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .sales import PAYHIP, Sale, SalesLedger, _local_date, make_sale
from .store import ShopStore

log = logging.getLogger(__name__)

IMPORTS = "imports"
PREFIX = "payhip:"  # Payhip ids can never clash with Gumroad ids in the ledger
MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
MAX_CENTS = 100_000_000  # $1,000,000: anything above is a misread column, not a sale

# Column names Payhip may use, compared lower-case with spaces squeezed. The first three are required.
# Not yet checked against a real export: an export with other names gets the "couldn't read" line, never numbers.
COLUMNS: dict[str, tuple[str, ...]] = {
    "id": ("transaction id", "order id", "payment id", "sale id", "id"),
    "date": ("date", "transaction date", "order date", "purchase date", "created at", "created"),
    "price": ("amount", "amount paid", "price", "total", "sale amount", "gross"),
    "product": ("product", "product name", "product title", "item", "item name"),
    "product_id": ("product id", "product key", "product code"),
    "currency": ("currency", "currency code"),
    "status": ("status", "payment status", "refunded", "refund status"),
}
REQUIRED = ("id", "date", "price")
_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%b %d, %Y %I:%M %p", "%b %d, %Y", "%B %d, %Y %I:%M %p",
                 "%B %d, %Y")
_REFUND = re.compile(r"refund|chargeback|reversed|cancel|fail|pending")
_YES = {"yes", "true", "1", "y"}
_SLUG = re.compile(r"[^a-z0-9]+")


class ImportMissing(Exception):
    """The Payhip export can't be used."""


class NoExport(ImportMissing):
    """No `payhip*.csv` in the imports folder."""


class BadExport(ImportMissing):
    """Empty, too big, unreadable, or without the columns a sale needs."""


def imports_dir(store: ShopStore) -> Path:
    return store.root / IMPORTS


def newest_export(store: ShopStore) -> Path:
    """The newest `payhip*.csv` (any case) in `data/shop/imports/`, by modified time. Raises NoExport."""
    try:
        found = [(p.stat().st_mtime, p) for p in imports_dir(store).iterdir()
                 if p.name.lower().startswith("payhip") and p.name.lower().endswith(".csv") and p.is_file()]
    except OSError:
        raise NoExport("no folder") from None
    if not found:
        raise NoExport("no file")
    return max(found, key=lambda f: f[0])[1]


def _key(header: object) -> str:
    return " ".join(str(header or "").replace("﻿", "").lower().split())


def _columns(headers: list[str]) -> dict[str, tuple[str, ...]]:
    """Our field name -> the export's header(s), for the columns we know. Raises BadExport without the required ones.
    The first alias found is used, except for "status": every status-like column is kept, so a separate "Refunded"
    column next to "Status" still skips a refunded sale."""
    by_key = {_key(h): h for h in headers if h is not None}
    found: dict[str, tuple[str, ...]] = {}
    for name, aliases in COLUMNS.items():
        present = tuple(dict.fromkeys(by_key[a] for a in aliases if a in by_key))
        if present:
            found[name] = present if name == "status" else present[:1]
    if any(name not in found for name in REQUIRED):
        raise BadExport("unknown columns")
    return found


def _narrow(row: dict[str, str], columns: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """Only the sale columns of one CSV row. Several status columns are joined with "|"."""
    return {name: "|".join(row.get(h) or "" for h in headers) for name, headers in columns.items()}


def _cents(text: str) -> int | None:
    t = text.strip().upper().replace(",", "").replace(" ", "")
    t = t.removeprefix("USD").removesuffix("USD").removeprefix("US$").removeprefix("$")
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", t):
        return None  # negative, another currency sign, or not a number
    cents = int((Decimal(t) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return cents if cents <= MAX_CENTS else None


def _date(text: str) -> str:
    t = text.strip()
    try:
        return _local_date(t)
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError("not a date")


def _slug(name: str) -> str:
    return _SLUG.sub("-", name.lower()).strip("-")[:64]


def parse_row(row: dict[str, str]) -> Sale | None:
    """One sale from a narrowed row (keys from COLUMNS), or None when it can't be used. Never raises."""
    try:
        raw_id = " ".join((row.get("id") or "").split())
        if not raw_id:
            return None
        currency = (row.get("currency") or "").strip().upper()
        if currency and currency != "USD":
            return None  # one currency in the ledger: never mix dollars with euros
        statuses = [s.strip() for s in (row.get("status") or "").lower().split("|")]
        if any(_REFUND.search(s) or s in _YES for s in statuses):
            return None
        cents = _cents(row.get("price") or "")
        if cents is None:
            return None
        date = _date(row.get("date") or "")
        product = " ".join((row.get("product") or "").split())[:100]
        product_id = _slug(row.get("product_id") or "") or _slug(product)
        return make_sale(PREFIX + raw_id[:128], date, PREFIX + product_id, product, cents, source=PAYHIP)
    except (ValueError, TypeError, AttributeError, ArithmeticError):  # ArithmeticError covers decimal's errors
        return None


def parse_export(path: Path) -> tuple[list[Sale], int]:
    """(sales, skipped rows) from one export. Raises BadExport for a file that can't be read at all."""
    try:
        size = path.stat().st_size
        if size == 0 or size > MAX_BYTES:
            raise BadExport("empty or too big")
        sales: list[Sale] = []
        skipped = 0
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            columns = _columns(list(reader.fieldnames or []))
            for n, row in enumerate(reader):
                if n >= MAX_ROWS:
                    skipped += 1  # counted, so the spoken line says rows were left out (MAX_BYTES bounds the loop)
                    continue
                sale = parse_row(_narrow(row, columns))
                if sale is None:
                    skipped += 1
                else:
                    sales.append(sale)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        log.warning("Payhip export unreadable (%s)", type(exc).__name__)  # the type only: no row text
        raise BadExport("unreadable") from None
    return sales, skipped


def import_export(store: ShopStore, ledger: SalesLedger) -> tuple[int, int]:
    """Blocking: newest export -> ledger. Returns (new sales, skipped rows); re-importing adds 0.
    Raises NoExport or BadExport. Never touches Gumroad's sync time."""
    sales, skipped = parse_export(newest_export(store))
    added = ledger.add(sales)
    log.info("Payhip import: %d new, %d already there, %d rows skipped", added, len(sales) - added, skipped)
    return added, skipped
