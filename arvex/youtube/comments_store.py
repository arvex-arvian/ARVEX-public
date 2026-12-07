"""The local comment lists in data/ (#849, #1123), moved out of `comments.py` (#1768).

The comments set aside, and the viewers who already got a GUIDE reply. Nothing here touches YouTube. `comments.py`
imports every name back, so `from arvex.youtube.comments import X` keeps working.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .comments_types import YouTubeComment


def held_ids(path: Path) -> set[str]:
    """The ids already set aside, so the next check doesn't sort them again."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(e.get("id")) for e in old if isinstance(e, dict)} if isinstance(old, list) else set()


GUIDE_KEPT = 2000  # (video, viewer) pairs that already got a GUIDE reply; the oldest drop off


def guide_replied(path: Path) -> set[tuple[str, str]]:
    """(video id, viewer) pairs that already got a GUIDE reply (#1123); empty for a missing or broken file."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {(str(e[0]), str(e[1])) for e in old if isinstance(e, list) and len(e) == 2} \
        if isinstance(old, list) else set()


def remember_guide(path: Path, pairs: list[tuple[str, str]]) -> None:
    """Add (video id, viewer) pairs that just got a GUIDE reply, keeping the newest GUIDE_KEPT. Raises OSError."""
    if not pairs:
        return
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = []
    kept = [[str(e[0]), str(e[1])] for e in old if isinstance(e, list) and len(e) == 2] \
        if isinstance(old, list) else []
    kept += [[video, viewer] for video, viewer in pairs if [video, viewer] not in kept]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(kept[-GUIDE_KEPT:], ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def hold(path: Path, comments: list[YouTubeComment]) -> None:
    """Keep spam and rude comments in a local list (data/ is git-ignored). Nothing is deleted on YouTube."""
    if not comments:
        return
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = []
    old = old if isinstance(old, list) else []
    seen = {e.get("id") for e in old if isinstance(e, dict)}
    old += [{"id": c.id, "author": c.author, "text": c.text} for c in comments if c.id not in seen]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(old, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
