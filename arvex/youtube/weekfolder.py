"""The weekly Shorts batch's files inside each Short's folder (#1113): `manifest.json` and the recent topics.

Moved out of `week.py` (#1769), which re-exports every name here so `from arvex.youtube.week import X` keeps
working. Standard library only, no Claude, no network.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from .weekpick import FRIDAY, TUESDAY

MANIFEST = "manifest.json"  # in each Short's folder: its joke, tip with sources, and planned day
RECENT_TOPICS = 20


def post_of(folder: Path) -> tuple[date, str | None] | None:
    """The planned day and Revo's slot letter in a Short folder's `manifest.json`; None for no manifest, a broken
    one or a day that isn't a Tuesday or Friday. Never raises."""
    try:
        post = json.loads((folder / MANIFEST).read_text(encoding="utf-8")).get("post")
        day = date.fromisoformat(post["date"])
        letter = post.get("slot")
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None
    if day.weekday() not in (TUESDAY, FRIDAY):
        return None
    return day, letter if letter in ("A", "B") else None


def write_manifest(folder: Path, data: dict) -> None:
    """Write `manifest.json` in a Short folder atomically. Raises OSError when it can't."""
    tmp = folder / (MANIFEST + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, folder / MANIFEST)


def recent_topics(shorts_root: Path, channel_id: str, limit: int = RECENT_TOPICS) -> list[str]:
    """The topics of the channel's newest Shorts, newest first, so a new week doesn't repeat them."""
    try:
        folders = sorted((p for p in shorts_root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    except OSError:
        return []
    found: list[str] = []
    for folder in folders:
        if len(found) >= limit:
            break
        try:
            script = json.loads((folder / "script.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(script, dict) and script.get("channel") == channel_id and isinstance(script.get("topic"), str):
            found.append(script["topic"])
    return found
