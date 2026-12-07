"""The office alarm's shared settings and small helpers (moved out of scripts/office_alarm.py in #1772).

scripts/office_alarm.py re-exports every name here, so `from scripts.office_alarm import ...` keeps working.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from arvex.config import PROJECT_ROOT
from arvex.watch.gitea import safe_url

SELF_EVERY = timedelta(minutes=55)  # hourly on a 5-minute task: under 60, so it can't slip to every 65


class Setup(Exception):
    """Something the alarm needs isn't set; the message is safe to print."""


def _path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name, "").strip() or default)


def _outside_url(host: str) -> str:
    url = host if "://" in host else f"https://{host}"
    if not safe_url(url):
        raise Setup("--outside needs an https address (or this PC)")
    return url


def _copy_root() -> Path:
    """The copy of ARVEX the self-check measures: ARVEX_COPY, else the checkout this script runs from."""
    chosen = os.environ.get("ARVEX_COPY", "").strip()
    return Path(chosen) if chosen else PROJECT_ROOT


def _cost_cache() -> Path | None:
    """The dashboard's cost cache (`office_dashboard.py --cost-cache`), for the upload check (#1303). Blank: skipped."""
    chosen = os.environ.get("ARVEX_COST_CACHE", "").strip()
    return Path(chosen) if chosen else None


def _now() -> datetime:
    return datetime.now(timezone.utc)
