"""What the iPhone app's Dashboard shows: the PC's health, what ARVEX runs and watches, what it did lately and
why recent replies were slow.

Read-only by construction: this module only reads. It never starts, cancels or resumes anything, and it
passes on nothing but labels, ages and masked names (never an action's arguments, results or transcripts).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from . import mouse_link
from .actionlog import ActionLog, mask_text

log = logging.getLogger(__name__)

READ_TIMEOUT = 5.0  # seconds for any one reading; a slow one shows as null instead of holding the page
MAX_ITEMS = 20  # jobs or watchers listed
RECENT_ACTIONS = 10
RECENT_SLOW = 8  # timed replies in the "Why slow?" section
LABEL_CHARS = 60


async def _read(fn: Callable[[], Any], default: Any = None) -> Any:
    """`fn` on a worker thread; what it returns, or `default` if it raises or hangs."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn), READ_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 - psutil missing, no sensor, a locked file: show null, carry on
        log.debug("Dashboard reading failed (%s)", type(exc).__name__)
        return default


def _percent(value: Any) -> float | None:
    return round(float(value), 1) if isinstance(value, (int, float)) else None


def recent_actions(entries: list[dict], limit: int = RECENT_ACTIONS) -> list[dict]:
    """The last `limit` log entries, newest first, as time, tool, decision and who asked (voice, phone...)."""
    return [{"time": mask_text(str(e.get("time", "")), 40), "tool": mask_text(str(e.get("tool", "")), 40),
             "decision": mask_text(str(e.get("decision", "")), 20), "source": mask_text(str(e.get("source", "")), 20)}
            for e in reversed(entries[-limit:])]


def slow_replies(speed: Any, limit: int = RECENT_SLOW) -> list[dict]:
    """The last `limit` timed replies, newest first: times, steps and ARVEX's own reason, never what was said."""
    if speed is None:
        return []
    try:
        return [r.as_dict() for r in speed.recent(limit)]
    except Exception:  # noqa: BLE001 - the section shows empty rather than break the page
        log.debug("Dashboard speed reading failed", exc_info=True)
        return []


async def build_dashboard(*, reader: Any, jobs: Any, watchlist: Any, actions: ActionLog | None,
                          paused: bool, now: Callable[[], float] = time.time, speed: Any = None) -> dict:
    """The dashboard's JSON. Any source may be None (that part is off); a failing one gives null or an empty list."""
    battery = await _read(reader.battery) if reader is not None else None
    cpu = await _read(reader.cpu) if reader is not None else None
    memory = await _read(reader.memory) if reader is not None else None
    mouse = await _read(mouse_link.read_states, {pc: mouse_link.UNKNOWN for pc in mouse_link.PCS})
    entries = await _read(actions.read, []) if actions is not None else []
    stamp = now()
    job_rows = [{"label": mask_text(j.label, LABEL_CHARS), "status": str(j.status),
                 "age": max(0, round(stamp - j.started_at))}
                for j in (jobs.list() if jobs is not None else [])[:MAX_ITEMS]]
    watcher_rows = [{"label": mask_text(w.label, LABEL_CHARS), "age": max(0, round(watchlist.age(w)))}
                    for w in (watchlist.list() if watchlist is not None else [])[:MAX_ITEMS]]
    return {
        "online": True,  # answering at all means the PC is up
        "paused": bool(paused),
        "battery": {"percent": round(float(battery.percent)), "plugged_in": bool(battery.charging)}
        if battery is not None else None,
        "cpu": _percent(cpu),
        "memory": _percent(memory),
        "mouse": mouse,  # {"DILSHAN": "linked" | "not linked" | "unknown", "PRIVATE": ...} (#1875)
        "jobs": job_rows,
        "watchers": watcher_rows,
        "recent_actions": recent_actions(entries if isinstance(entries, list) else []),
        "speed": slow_replies(speed),
    }
