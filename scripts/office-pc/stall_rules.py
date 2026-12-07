"""The stall alerts' shared rules (#2353): thresholds, quiet hours, the 7am repeat and the office alerts switch.

On 3 Dec the office merged nothing from 3:29am, with no buildable ticket left and 6 sent-back PRs parked, and the
night's pushes were not heard. `stuck_alert.py` (the Delivery Lead) and `heartbeat_merges.py` (the watch on the other
laptop) both read these, so each number lives here once. Copy this file next to both. No Gitea, no network.
"""
from __future__ import annotations

import json
import pathlib
import time
from datetime import datetime

# Nothing merged this long while PRs are open is a stall: the office alarm's MERGES_STOPPED_AFTER
# (arvex/watch/office_checks_facts.py, 45 minutes), kept equal by a test.
STUCK_AFTER = 45 * 60
CAUSE_AFTER = 15 * 60  # the cause push follows the "stuck" push by this much
QUEUE_LOW = 3  # fewer tickets a developer can start than this ...
SLOT_FREE_AFTER = 30 * 60  # ... while a runner slot has been free this long is "queue low"
AUDIT_FRESH = 20 * 60  # the merge audit's last merge counts while the audit ran in the last two rounds (10 min each)
NIGHT_FROM, MORNING = 23, 7  # quiet hours on the PC clock, as the digest and the starve guard
# The "turn off office alerts" voice command's file (arvex/skills/office_alerts.py), in ARVEX's data on DILSHAN
ALERTS_FILE = pathlib.Path(r"C:\Users\dilsh\ARVEX\data\office_alerts.json")
MODES = ("all", "urgent", "off")


def last_merge(state: dict, now: float) -> float | None:
    """The newest merge the Delivery Lead's merge audit has seen (`audited_until`). None (unknown) before its first
    run, or when it last finished (`audited_at`) over AUDIT_FRESH ago: a skipped or failed audit leaves an old merge
    time behind while PRs may well be merging, and that must not read as a stall (#2355 review)."""
    at = state.get("audited_at")
    if not isinstance(at, (int, float)) or isinstance(at, bool) or now - at > AUDIT_FRESH:
        return None
    try:
        return datetime.fromisoformat(str(state.get("audited_until")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def night(at: float) -> bool:
    hour = time.localtime(at).tm_hour
    return hour >= NIGHT_FROM or hour < MORNING


def alerts_mode(path: pathlib.Path | None = None) -> str:
    """The office alerts switch: "all", "urgent" or "off". A missing or broken file is "all", as the skill reads it."""
    try:
        mode = json.loads((path or ALERTS_FILE).read_text(encoding="utf-8")).get("mode")
    except (OSError, ValueError, AttributeError):
        return "all"
    return mode if mode in MODES else "all"


def silenced(mode: str, urgent: bool) -> bool:
    """The voice command's rule: "off" silences every office push, "urgent" all but the urgent ones."""
    return mode == "off" or (mode == "urgent" and not urgent)


def due(told: dict, key: str, now: float) -> bool:
    """Push `key` now? Once when it starts (at any hour), then once more after 7am when the first push came at night
    (#2353: nobody hears a 3am push). `told[key]` is {"at", "morning"}; drop it with `clear` when the problem ends."""
    entry = told.get(key)
    if not isinstance(entry, dict) or not isinstance(entry.get("at"), (int, float)):
        return True
    return night(entry["at"]) and not entry.get("morning") and not night(now)


def mark(told: dict, key: str, now: float) -> None:
    """Record a push that went out: the first one, or the 7am repeat."""
    if isinstance(told.get(key), dict) and isinstance(told[key].get("at"), (int, float)):
        told[key]["morning"] = True
    else:
        told[key] = {"at": now}
