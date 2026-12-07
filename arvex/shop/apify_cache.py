"""Apify earnings: the month cache in `data/earning/apify.json`, moved out of `apify.py` (#1744)."""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from .apify_model import _YM, FRESH_SECONDS, KEEP_MONTHS, MonthEarnings


@dataclass(frozen=True)
class Cached:
    earnings: MonthEarnings
    fetched_at: dt.datetime  # naive local time, like the routine's clock

    def fresh(self, now: dt.datetime) -> bool:
        return 0 <= (now - self.fetched_at).total_seconds() < FRESH_SECONDS


class EarningsCache:
    """`data/earning/apify.json`: the last value seen for each month, with when it was fetched. Amounts only:
    no token, no account id. A missing or broken file reads as empty."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def read(self) -> dict[str, Cached]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        months = raw.get("months") if isinstance(raw, dict) else None
        found: dict[str, Cached] = {}
        for ym, entry in (months or {}).items() if isinstance(months, dict) else ():
            try:
                net = entry["net_cents"]
                if not _YM.fullmatch(str(ym)) or isinstance(net, bool) or not isinstance(net, int):
                    continue
                found[ym] = Cached(MonthEarnings(ym, net, bool(entry.get("final"))),
                                   dt.datetime.fromisoformat(entry["fetched_at"]).replace(tzinfo=None))
            except (KeyError, TypeError, ValueError):
                continue  # one odd entry must not hide the rest
        return found

    def get(self, ym: str) -> Cached | None:
        return self.read().get(ym)

    def put(self, earnings: MonthEarnings, when: dt.datetime) -> None:
        with self._lock:
            months = self.read()
            months[earnings.ym] = Cached(earnings, when)
            keep = sorted(months)[-KEEP_MONTHS:]
            data = {"months": {ym: {"net_cents": months[ym].earnings.net_cents, "final": months[ym].earnings.final,
                                    "fetched_at": months[ym].fetched_at.isoformat(timespec="seconds")}
                               for ym in keep}}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
