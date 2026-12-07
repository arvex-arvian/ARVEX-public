"""The queue line on the HQ page (#1593): how many tickets are ready, and since when the refill has found nothing.

The hourly top-up writes it after each run (scripts/office_alarm.py); scripts/office_dashboard_spend.py reads it.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from arvex.watch.office_state import _iso, save_atomic

log = logging.getLogger(__name__)

QUEUE_STATUS_FILE = "office_queue.json"  # {"ready": N, "dry_since": time or null, "at": time}


def write_queue_status(path: Path, ready: int, dry: dict[str, Any] | None, now: datetime) -> None:
    """Write the status in one piece, so the page never reads half a file. `dry` is the alarm's open queue_dry
    entry. A write that fails is only a stale page."""
    status = {"ready": ready, "dry_since": dry["since"] if dry else None, "at": _iso(now)}
    try:
        save_atomic(path, json.dumps(status))
    except OSError as exc:
        log.warning("could not write the queue status to %s: %s", path, exc)
