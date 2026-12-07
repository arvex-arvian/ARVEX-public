"""Apify earnings from the Analytics export (#1250): the newest CSV in `data/earning/apify/`, read locally.

Apify publishes no publisher-earnings API that we could confirm (#1073), so this is the only source ARVEX uses:
Dilshan saves the export from Console > Insights > Analytics into the folder, and "how much did Apify make last
month?" reads it. No network, no token.

The shape we expect is a CSV (comma separated, an Excel BOM is fine) with a header row naming three columns, in
any order and any case; other columns are ignored:

    Date,Revenue (USD),Platform cost (USD)
    2026-10-01,10.00,0.50
    2026-10-02,5.50,0.25

`Date` may be `Month` instead, and holds a day (`2026-10-01`) or a month (`2026-10`); the rows of one month are
added up. Amounts are US dollars, `$` and thousands commas allowed. This is our best reading of Apify's docs and
waits on a redacted real export (tests/fixtures/apify_export.csv). So the parser fails closed: a missing column,
an odd date or amount, or no row for the month asked is `EarningsUnavailable`, never $0 or a guess.
"""

from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
import logging
import re
from collections.abc import Callable
from pathlib import Path

from .apify_model import _YM, TIMEOUT, EarningsUnavailable, MonthEarnings, NotConnected, _usd, net_month, shift_month

log = logging.getLogger(__name__)

EXPORT_DIR = "apify"  # in data/earning/, next to the cache file
MAX_BYTES = 5_000_000  # an analytics export is kilobytes; anything this big is not one
_DATE = ("date", "month")
_REVENUE = ("revenue (usd)", "revenue")
_COST = ("platform cost (usd)", "platform cost")
_DAY_OR_MONTH = re.compile(r"(\d{4}-\d{2})(?:-\d{2})?")


class MonthNotInExport(EarningsUnavailable):
    """The export was read, but it has no row for the month asked: a newer export is needed, not a fixed file."""


class ExportFile:
    """Reads one month from the newest CSV export in `folder` (by modified time). Raises NotConnected when there is
    no export at all, and EarningsUnavailable when there is one that can't be read.

    The export only holds the days up to when it was saved, so a month is final only if the 14th rule holds on the
    save date too, never on today alone. With `whole_month` (the monthly check), an export saved before the month
    ended counts as no export for that month: NotConnected, so the check stays quiet and caches nothing."""

    def __init__(self, folder: Path, today: Callable[[], dt.date] = dt.date.today, timeout: float = TIMEOUT,
                 whole_month: bool = False) -> None:
        self.folder = Path(folder)
        self._today = today
        self._timeout = timeout
        self.whole_month = whole_month

    async def month(self, ym: str) -> MonthEarnings:
        if not _YM.fullmatch(ym):
            raise ValueError(f"not a month: {ym!r}")
        try:
            return await asyncio.wait_for(asyncio.to_thread(self.read_month, ym), self._timeout)
        except asyncio.TimeoutError:  # not the builtin TimeoutError on Python 3.10
            log.warning("Reading the Apify export took too long")
            raise EarningsUnavailable("the export took too long") from None

    def newest(self) -> Path:
        if not self.folder.is_dir():
            raise NotConnected("no export folder")
        # Skip hidden files and Excel's "~$name" lock file, which is newest while the export is open in Excel.
        # Only CSV files: Windows' desktop.ini or Thumbs.db, or an .xlsx copy, must not hide the export.
        files = [p for p in self.folder.iterdir()
                 if p.is_file() and p.suffix.lower() == ".csv" and not p.name.startswith((".", "~"))]
        if not files:
            raise NotConnected("no export yet")
        return max(files, key=lambda p: p.stat().st_mtime)

    def read_month(self, ym: str) -> MonthEarnings:
        try:
            path = self.newest()
            stat = path.stat()
            saved = dt.date.fromtimestamp(stat.st_mtime)
            if self.whole_month and saved < _first_day(shift_month(ym, 1)):
                raise NotConnected(f"the export was saved before {ym} ended")
            if stat.st_size > MAX_BYTES:
                raise EarningsUnavailable("the export is too big")
            text = _decode(path.read_bytes())
        except EarningsUnavailable:
            raise
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("The Apify export could not be read (%s)", type(exc).__name__)
            raise EarningsUnavailable("the export could not be read") from None
        try:
            return parse_export(text, ym, min(self._today(), saved))
        except EarningsUnavailable as exc:
            log.warning("The Apify export was not understood: %s", exc)  # our own reason, never an amount
            raise


def _first_day(ym: str) -> dt.date:
    return dt.date(int(ym[:4]), int(ym[5:7]), 1)


def _decode(data: bytes) -> str:
    """UTF-8 (with or without Excel's BOM), else cp1252: what Excel writes when it saves a CSV again."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def _column(header: list[str], names: tuple[str, ...]) -> str:
    found = [h for h in header if h.strip().lower() in names]
    if len(found) != 1:
        raise EarningsUnavailable(f"the export needs one {names[0]!r} column")
    return found[0]


def _amount(value: str | None) -> float:
    text = (value or "").strip().removeprefix("$").replace(",", "")
    try:
        usd = _usd(float(text))
    except ValueError:
        usd = None
    if usd is None:
        raise EarningsUnavailable("the export has an amount that is not a number")
    return usd


def parse_export(text: str, ym: str, today: dt.date) -> MonthEarnings:
    """The month `ym` from an export's text (the shape is in the module docstring), or EarningsUnavailable."""
    try:
        reader = csv.DictReader(io.StringIO(text.removeprefix("﻿")))  # Excel's BOM
        header = list(reader.fieldnames or [])
        date, revenue, cost = _column(header, _DATE), _column(header, _REVENUE), _column(header, _COST)
        revenue_usd = cost_usd = 0.0
        rows = 0
        for row in reader:
            when = _DAY_OR_MONTH.fullmatch((row.get(date) or "").strip())
            if when is None or not _YM.fullmatch(when.group(1)):
                raise EarningsUnavailable("the export has a date we can't read")
            row_revenue, row_cost = _amount(row.get(revenue)), _amount(row.get(cost))
            if when.group(1) == ym:
                revenue_usd += row_revenue
                cost_usd += row_cost
                rows += 1
    except csv.Error:
        raise EarningsUnavailable("the export is not a CSV file") from None
    if not rows:
        raise MonthNotInExport(f"the export has no row for {ym}")
    return net_month(ym, revenue_usd, cost_usd, today)
