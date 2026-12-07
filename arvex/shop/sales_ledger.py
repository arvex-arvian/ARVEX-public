"""Shop sales: the ledger in `data/shop/sales.jsonl` and the totals, moved out of `sales.py` (#1744).

A `Sale` is exactly what goes to disk; a buyer's email never does.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from collections import Counter
from dataclasses import asdict

from .sales_model import _FIELDS, BEFORE_LEDGER, GUMROAD, LEDGER, SHOPS, SYNC_FILE, Sale
from .store import ShopStore


class SalesLedger:
    """`data/shop/sales.jsonl` (one Sale per line) and `sales-sync.json` (when each shop last synced,
    `{"gumroad": iso, "leanpub": iso}`; the #865 `{"synced_at": iso}` is Gumroad's)."""

    def __init__(self, store: ShopStore) -> None:
        self.store = store
        self.path = store.root / LEDGER
        self.sync_path = store.root / SYNC_FILE

    def read(self) -> list[Sale]:
        sales: list[Sale] = []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return sales
        for line in lines:
            try:
                data = json.loads(line)
                # Unknown keys are dropped, so a line from newer code still loads (and a revert stays safe).
                if "source" not in data and data.get("platform") in SHOPS:  # Payhip's first name for the field
                    data["source"] = data["platform"]
                sales.append(Sale(**{k: v for k, v in data.items() if k in _FIELDS}))
            except (ValueError, TypeError, AttributeError):
                continue  # a torn or edited line must not hide the rest
        return sales

    def add(self, sales: list[Sale]) -> int:
        """Append the sales whose (shop, id) is not there yet: ids can repeat across shops. Returns how many
        were new."""
        with self.store.lock:
            seen = {(s.source, s.id) for s in self.read()}
            fresh: list[Sale] = []
            for sale in sales:
                if (sale.source, sale.id) not in seen:
                    seen.add((sale.source, sale.id))
                    fresh.append(sale)
            if fresh:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.writelines(json.dumps(asdict(s)) + "\n" for s in fresh)
            return len(fresh)

    def _synced(self) -> dict[str, str]:
        try:
            data = json.loads(self.sync_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        if "synced_at" in data:  # the #865 file
            data.setdefault(GUMROAD, data.pop("synced_at"))
        return {k: v for k, v in data.items() if k in SHOPS and isinstance(v, str)}

    def mark_synced(self, when: dt.datetime, source: str = GUMROAD) -> None:
        with self.store.lock:
            synced = self._synced()
            synced[source] = when.isoformat()
            self.sync_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.sync_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(synced), encoding="utf-8")
            os.replace(tmp, self.sync_path)

    def synced_at(self, source: str = GUMROAD) -> dt.datetime | None:
        try:
            return dt.datetime.fromisoformat(self._synced()[source])
        except (KeyError, ValueError):
            return None


def sync_start(sales: list[Sale], today: dt.date, source: str = GUMROAD) -> dt.date:
    """Where an incremental sync starts: a day before the shop's newest sale (dedupe covers the overlap),
    or the 1st of the month on the first run."""
    dates = [s.date for s in sales if s.source == source and s.date != BEFORE_LEDGER]
    if not dates:
        return today.replace(day=1)
    try:
        return dt.date.fromisoformat(max(dates)) - dt.timedelta(days=1)
    except ValueError:
        return today.replace(day=1)


def _shop(sales: list[Sale], source: str | None) -> list[Sale]:
    return sales if source is None else [s for s in sales if s.source == source]


def today(sales: list[Sale], day: dt.date, source: str | None = None) -> tuple[int, int]:
    """(count, net cents) for one day, from one shop or (None) every shop."""
    mine = [s for s in _shop(sales, source) if s.date == day.isoformat()]
    return len(mine), sum(s.net_cents for s in mine)


def month(sales: list[Sale], ym: str, source: str | None = None) -> tuple[int, int]:
    """(count, net cents) for a month, `ym` like "2026-10". The #861 tracker can call this."""
    mine = [s for s in _shop(sales, source) if s.date.startswith(ym)]
    return len(mine), sum(s.net_cents for s in mine)


def best_seller(sales: list[Sale], ym: str, source: str | None = None) -> str | None:
    """The product name with the most sales in the month (ties: more money, then name), or None."""
    mine = [s for s in _shop(sales, source) if s.date.startswith(ym) and s.product]
    if not mine:
        return None
    counts = Counter(s.product for s in mine)
    net = Counter()
    for s in mine:
        net[s.product] += s.net_cents
    return min(counts, key=lambda p: (-counts[p], -net[p], p))
