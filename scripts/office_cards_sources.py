"""The HQ EARNINGS, REPORTS and ACCOUNTS cards (moved out of scripts/office_cards.py, #1773).

scripts/office_cards.py re-exports the functions here, so `office_cards.<name>` keeps working.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from scripts.office_cards_io import (
    _REPORT,
    LEDGERS,
    PLATFORMS,
    REPORT_DIR,
    STATUSES,
    NoSource,
    _iso,
    _money,
    _mtime,
    _name,
    _read_json,
    _tail,
    _when,
)


def earnings(root: Path, now: datetime) -> dict:
    path = next((root / p for p in LEDGERS if (root / p).is_file()), None)
    if path is None:
        raise NoSource("ledger")
    lines = _tail(path)
    rows: list[tuple[date, int, str]] = []
    for line in lines:  # only date, net_cents and currency are read: nothing else is copied
        cents, day = line.get("net_cents"), line.get("date")
        cur = line.get("currency", "USD")
        if isinstance(cents, int) and not isinstance(cents, bool) and isinstance(day, str) \
                and isinstance(cur, str) and re.fullmatch(r"[A-Z]{3}", cur):
            try:
                rows.append((date.fromisoformat(day[:10]), cents, cur))
            except ValueError:
                continue
    currency = rows[-1][2] if rows else "USD"  # one currency, as the ledger stores it: never converted or mixed
    rows = [r for r in rows if r[2] == currency]
    today = now.date()
    month = sum(c for d, c, _ in rows if (d.year, d.month) == (today.year, today.month))
    total = sum(c for _, c, _ in rows)
    spark = []
    for back in range(5, -1, -1):
        y, m = divmod(today.year * 12 + today.month - 1 - back, 12)
        spark.append(sum(c for d, c, _ in rows if (d.year, d.month) == (y, m + 1)) / 100)
    if path.name == "sales.jsonl":
        synced = _when(_read_json(path.with_name("sales-sync.json")).get("synced_at"))
        updated = synced or _mtime(path)
    else:
        updated = datetime.combine(max((d for d, _, _ in rows), default=_mtime(path).date()), time(),
                                   tzinfo=timezone.utc)
    return {"status": "MEASURED", "text": "Net income so far, from the money log.", "v1": _money(total, currency),
            "v2": _money(month, currency), "l1": "TOTAL", "l2": "THIS MONTH", "spark": spark,
            "updated_at": _iso(updated), "source": path.parent.name + "-ledger", "link": None}


def _git_time(root: Path, rel: str) -> datetime | None:
    try:
        done = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cI", "--", rel],
                              capture_output=True, text=True, timeout=5, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return _when(done.stdout.strip())


def reports(root: Path, now: datetime, web: str = "", repo: str = "arvex/ARVEX") -> dict:
    folder = root / REPORT_DIR
    try:
        files = sorted(p.name for p in folder.iterdir() if _REPORT.match(p.name))
    except OSError:
        raise NoSource("reports") from None
    if not files:
        raise NoSource("no reports")
    newest = files[-1]
    newest_day = _REPORT.match(newest).group(1)  # type: ignore[union-attr]
    days = Counter(_REPORT.match(f).group(1) for f in files)  # type: ignore[union-attr]
    today = now.date()
    spark = [days[(today - timedelta(days=i)).isoformat()] for i in range(13, -1, -1)]
    link = f"{web.rstrip('/')}/{repo}/src/branch/main/{REPORT_DIR}/{newest}" if web else None
    updated = _git_time(root, f"{REPORT_DIR}/{newest}") or _mtime(folder / newest)
    return {"status": "SYNC", "text": f"Newest daily report: {newest_day}. Tap to open it.",
            "v1": f"{len(files):02d}", "v2": newest_day[5:], "l1": "TOTAL", "l2": "LATEST", "spark": spark,
            "updated_at": _iso(updated), "source": "daily-reports", "link": link}


def accounts(root: Path, now: datetime) -> dict:
    path = root / PLATFORMS
    try:
        raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        raise NoSource("platforms") from None
    if not isinstance(raw, list):
        raise NoSource("platforms")
    rows = [(_name(p.get("name")), p.get("status"))
            for p in raw if isinstance(p, dict) and p.get("status") in STATUSES and _name(p.get("name"))]
    if not rows:
        raise NoSource("no platforms")
    live = [r for r in rows if r[1] == "live"]
    left = len(rows) - len(live)
    spark = list(range(1, len(live) + 1))  # the live count as each platform went live
    return {"status": "ONLINE", "text": "Live: " + (", ".join(r[0] for r in live[:6]) or "none yet") + ".",
            "v1": str(len(live)), "v2": f"{left} TO GO" if left else "ALL LIVE", "l1": "LIVE", "l2": "NEXT UP",
            "spark": spark or [0, 0],
            "updated_at": _iso(_git_time(root, PLATFORMS) or _mtime(path)), "source": "earning-platforms",
            "link": None}
