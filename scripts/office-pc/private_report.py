r"""PRIVATE's runner pause as DILSHAN last heard it (#1665), for runner_guard.py and the health page.

PRIVATE's runner stops taking jobs while Dilshan uses it or memory is low (private_pause.py), so Gitea shows it
offline. PRIVATE sends its pause in the keep-warm beat it posts every minute, and ARVEX's phone server on DILSHAN
keeps it in `data\runner_pauses.json` (arvex/watch/runner_report.py), each runner with `until`: when the report stops
counting (15 minutes after it came). A report past its `until` hides nothing, so a PRIVATE that really died is still
told. Read only: nothing here writes the file.
"""
from __future__ import annotations

import json
import pathlib
import time
from datetime import datetime

REPORT = pathlib.Path(r"C:\Users\dilsh\ARVEX\data\runner_pauses.json")  # written by ARVEX's beat route
PLANNED = ("draining", "paused")
FRESH = 15 * 60  # arvex/watch/runner_report.FRESH (this copy can't import ARVEX); a test keeps the two equal


def load(path: pathlib.Path | None = None) -> dict:
    """The reports by runner name. Missing or broken: none (so nothing is hidden)."""
    try:
        data = json.loads((path or REPORT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    runners = data.get("runners") if isinstance(data, dict) and data.get("v") == 1 else None
    return {k: v for k, v in runners.items() if isinstance(v, dict)} if isinstance(runners, dict) else {}


def epoch(value) -> float | None:
    """An ISO time with a zone (`2026-11-30T11:55:00Z`) as epoch seconds, else None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.timestamp() if when.tzinfo is not None else None


def fresh(report: dict, now: float) -> bool:
    """Under its `until`, and that no further ahead than FRESH (a far-off time must not hide an outage for good)."""
    until = epoch(report.get("until"))
    return until is not None and now < until <= now + FRESH


def planned(reports: dict, now: float) -> set[str]:
    """Runners on a fresh reported pause: not offline, the runner guard's `offline:` push skips them."""
    return {name for name, r in reports.items() if r.get("state") in PLANNED and fresh(r, now)}


def clock(when: float) -> str:
    return time.strftime("%I:%M%p", time.localtime(when)).lstrip("0").lower()
