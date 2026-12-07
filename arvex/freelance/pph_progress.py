"""Where ARVEX is in the 7 PeoplePerHour offers (#1077): the next day to post and the date it last filled one.

Kept in `data/pph/progress.json` (git-ignored) as `{"next_day": n, "last_filled": "YYYY-MM-DD"}` and nothing else:
no offer text, no account details. A missing or broken file means Day 1, never filled, and never raises.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "pph" / "progress.json"


@dataclass(frozen=True)
class Progress:
    next_day: int = 1
    last_filled: dt.date | None = None

    def filled_today(self, today: dt.date) -> bool:
        return self.last_filled == today

    def filled(self, today: dt.date) -> Progress:
        return Progress(self.next_day, today)

    def published(self) -> Progress:
        return Progress(self.next_day + 1, self.last_filled)


def load(path: Path = DEFAULT_PATH) -> Progress:
    """The saved progress. A missing, unreadable or broken file gives Day 1, never filled."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Progress()
    except (OSError, ValueError) as exc:
        log.warning("The People Per Hour progress couldn't be read (%s); starting at Day 1", type(exc).__name__)
        return Progress()
    if not isinstance(data, dict):
        return Progress()
    day = data.get("next_day")
    day = day if isinstance(day, int) and not isinstance(day, bool) and day >= 1 else 1
    try:
        last = dt.date.fromisoformat(data["last_filled"]) if isinstance(data.get("last_filled"), str) else None
    except ValueError:
        last = None
    return Progress(day, last)


def save(progress: Progress, path: Path = DEFAULT_PATH) -> None:
    """Write the progress atomically. Raises OSError when it can't."""
    path.parent.mkdir(parents=True, exist_ok=True)
    last = progress.last_filled.isoformat() if progress.last_filled else None
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"next_day": progress.next_day, "last_filled": last}), encoding="utf-8")
    os.replace(tmp, path)
