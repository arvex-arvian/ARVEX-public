"""Auto bug tickets' two feeds (#1506, #1905), moved out of auto_bug_tickets.py (#1570, file size guard #1641):
PRIVATE's feed and the "DILSHAN's feed stopped" rule. auto_bug_tickets.py re-exports every name here.
"""
from __future__ import annotations

import json
import pathlib
from collections.abc import Callable

from bug_problems import FEED_STALE, problems

FEED_PRIVATE_NAME = "events-private.json"  # PRIVATE's feed, written by scripts/hq_feed_ingest.py (#1905)
PRIVATE_STALE = 180  # seconds: a PRIVATE feed older than this is "no data", so it makes no tickets


def private_problems(path: pathlib.Path, now: float, log: Callable[[str], None]) -> dict[str, dict]:
    """PRIVATE's problems, keyed `private:<key>` (so the same crash on both laptops stays two tickets).
    A missing, unreadable, mislabelled or stale feed gives nothing: that is "no data", never a ticket."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        events, beat = data.get("events") or [], data.get("beat")
        if data.get("host") != "private":
            return {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError) as exc:
        log(f"AUTO BUG: can't read the PRIVATE feed {path} ({type(exc).__name__})")
        return {}
    if not isinstance(beat, (int, float)) or isinstance(beat, bool) or now - beat > PRIVATE_STALE:
        return {}
    return {f"private:{k}": {**p, "host": "PRIVATE", "base": k, "title": f"[PRIVATE] {p['title']}"}
            for k, p in problems(events, now, None).items()}


def settle_stale_beat(state: dict, beat: float | None, now: float) -> tuple[float | None, bool]:
    """The beat problems() judges DILSHAN's feed by, and whether `state` changed (so it must be saved).
    After the PC sleeps or reboots the feed is hours old until bug_watch_feed.py writes again (every minute): only a
    beat that is still the same one on the next run is a stopped feed, so the first stale sighting judges no beat."""
    if beat is not None and now - beat > FEED_STALE:
        if state.get("stale_beat") != beat:
            state["stale_beat"] = beat
            return None, True
        return beat, False
    if "stale_beat" in state:
        del state["stale_beat"]
        return beat, True
    return beat, False
