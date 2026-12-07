"""The HQ cards' shared constants and small file, time and text helpers (moved out of scripts/office_cards.py, #1773).

scripts/office_cards.py re-exports the names here, so `office_cards.<name>` keeps working.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

TAIL = 2000  # lines read from the end of a jsonl file
NAME_MAX = 40
LEDGERS = ("data/earnings/ledger.jsonl", "data/shop/sales.jsonl")
UPLOADED = "data/youtube/shorts/uploaded.jsonl"
SETTINGS = "data/youtube/shorts-settings.json"
REPORT_DIR = "dilshans-requests/daily-reports"
PLATFORMS = "docs/earning/platforms.json"
STATUSES = ("live", "in_progress", "not_started")
SYMBOLS = {"USD": "US$", "AUD": "A$"}
_REPORT = re.compile(r"^(\d{4}-\d{2}-\d{2})-.*\.md$")


class NoSource(Exception):
    """The card's source file isn't there or can't be used: leave the card out."""


def _tail(path: Path) -> list[dict]:
    """The last TAIL JSON objects of a jsonl file; torn lines are skipped. NoSource when the file can't be read."""
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-TAIL:]
    except OSError:
        raise NoSource(path.name) from None
    out = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def _mtime(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


def _when(raw: object) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _iso(at: datetime) -> str:
    return at.astimezone(timezone.utc).isoformat(timespec="seconds")


def _name(raw: object) -> str:
    return re.sub(r"[^\w .&+'-]", "", str(raw))[:NAME_MAX].strip()


def _money(cents: int, currency: str) -> str:
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    text = f"{whole:,}" + (f".{part:02d}" if part else "")
    return f"{sign}{SYMBOLS.get(currency, currency + ' ')}{text}"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _ago(delta: timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h" if minutes < 2880 else f"{minutes // 1440} d"
