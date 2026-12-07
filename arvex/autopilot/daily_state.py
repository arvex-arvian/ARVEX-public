"""Daily Shorts mode (#1850): which channel gets 2 Shorts a day, and which Shorts were made for it.

- `data/autopilot/daily-shorts.json` holds `{"version": 1, "channel": "nova"}`, or `"channel": null` when the mode
  is off. It is written whole (temp file, then replace). A missing or broken file reads as off and never raises.
- A daily Short's folder gets a `daily.json` marker (`{"version": 1, "channel": "nova", "day": "2026-12-04"}`)
  once its video is made and it waits for Dilshan's OK. Only marked folders count toward today's two, so a run cut
  short or failing never counts, and a rerun or restart never makes a third. The marker is a file of its own, so
  rewriting `script.json` ("make it shorter") can't drop it.

Plain file helpers, no asyncio: callers run them in a thread.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date
from pathlib import Path

from ..youtube import channels

log = logging.getLogger(__name__)

SETTING = "ARVEX_DAILY_SHORTS"  # 1 adds the two daily jobs and lets the voice commands switch the mode
FILE = Path("autopilot") / "daily-shorts.json"  # under the data folder; git-ignored
MARKER = "daily.json"
PER_DAY = 2


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def load(path: Path) -> str | None:
    """The daily channel's id, or None when the mode is off. A missing, broken or unknown channel is off."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("The daily Shorts setting could not be read (%s); it counts as off.", type(exc).__name__)
        return None
    found = raw.get("channel") if isinstance(raw, dict) else None
    return found if channels.by_id(found) is not None else None


def save(path: Path, channel: str | None) -> None:
    """Turn the mode on for `channel`, or off with None. Raises OSError when it can't be saved."""
    _write(path, {"version": 1, "channel": channel})


def mark(folder: Path, channel: str, day: date) -> None:
    """Mark a made Short as one of `day`'s daily Shorts. Raises OSError when it can't be written."""
    _write(folder / MARKER, {"version": 1, "channel": channel, "day": day.isoformat()})


def marker(folder: Path) -> tuple[str, str] | None:
    """(channel, day) of a daily Short's folder, or None for any other Short or a broken marker."""
    try:
        raw = json.loads((folder / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("channel"), str) or not isinstance(raw.get("day"), str):
        return None
    return raw["channel"], raw["day"]


def folders(shorts_root: Path, channel: str) -> list[Path]:
    """Every daily Short folder for `channel`, any day. A missing Shorts folder is none."""
    try:
        found = [p for p in shorts_root.iterdir() if p.is_dir()]
    except OSError:
        return []
    return sorted(p for p in found if (m := marker(p)) is not None and m[0] == channel)


def made_today(shorts_root: Path, channel: str, day: date) -> int:
    """How many daily Shorts were made for `channel` on `day`."""
    return sum(1 for p in folders(shorts_root, channel) if marker(p) == (channel, day.isoformat()))
