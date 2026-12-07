"""The usage watch's state comment: its week, readings and sent warnings (moved out of scripts/usage_watch.py, #1773).

scripts/usage_watch.py re-exports the names here, so `usage_watch.<name>` keeps working.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from usage_watch_week import FORECAST_HOURS, THRESHOLDS, due_warnings, forecast, mel, week_end  # noqa: E402

MARKER = "<!-- usage-watch -->"
_STATE = re.compile(r"<!-- usage-watch-state: (\{.*?\}) -->", re.S)
# The plan figure counts as working while it was read within this long; after that the status
# comment says the real usage is unreadable and warnings are off.
PLAN_FRESH_HOURS = 24


def state_of(body: str) -> dict:
    match = _STATE.search(body or "")
    try:
        state = json.loads(match.group(1)) if match else {}
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def plan_recent(state: dict, now: datetime) -> bool:
    try:
        return now - datetime.fromisoformat(state["plan_at"]) <= timedelta(hours=PLAN_FRESH_HOURS)
    except (KeyError, TypeError, ValueError):
        return False


def current_week_end(state: dict, now: datetime, plan_resets: datetime | None) -> datetime:
    """The week end the bookkeeping uses. The stored end holds until it passes, so an hour on the
    estimate (Monday 10:00) never starts a new week while the plan's own reset is still ahead;
    only the plan reporting a clearly different reset (over 2 hours off) moves it early."""
    fresh = week_end(now, plan_resets)
    try:
        stored = datetime.fromisoformat(state["week_end"])
    except (KeyError, TypeError, ValueError):
        return fresh
    if now < stored and (plan_resets is None or abs(fresh - stored) <= timedelta(hours=2)):
        return stored
    if plan_resets is None and plan_recent(state, now):
        # The plan's week rolled over during an hour its read failed: keep the plan's weekday
        # and time, not Monday's, so the next plan hour doesn't start the week again.
        while stored <= now:
            stored += timedelta(days=7)
        return stored
    return fresh


def step(state: dict, now: datetime, percent: float, source: str,
         reset: datetime) -> tuple[dict, list[int], datetime | None]:
    """New state, the warnings to send now and the 100% forecast, for one reading.

    `source` is "plan" or "estimate". The two measure different things, so each keeps its own
    readings, and only the plan figure warns: an hour where the plan read fails can't send a false
    alarm, or use up a warning the plan figure still owes."""
    if state.get("week_end") != reset.isoformat():
        # plan_at carries over, so the first hour of a new week failing to read the plan doesn't
        # make the status comment claim it was never read; plan_recent() lets it expire.
        state = {"week_end": reset.isoformat(), "plan_at": state.get("plan_at"), "sent": {}, "readings": []}
    window = now - timedelta(hours=FORECAST_HOURS + 1)
    readings = [r for r in state.get("readings", [])
                if len(r) == 3 and r[2] == source and datetime.fromisoformat(r[0]) >= window]
    others = [r for r in state.get("readings", [])
              if len(r) == 3 and r[2] != source and datetime.fromisoformat(r[0]) >= window]
    eta = forecast(readings, now, percent)
    plan_at = now.isoformat(timespec="seconds") if source == "plan" else state.get("plan_at")
    sent_all = dict(state.get("sent") or {})
    sent = list(sent_all.get(source, []))
    # Only the plan figure warns. The estimate counts the office's own runs against a guess, so
    # it never sends an alarm, whatever its value, and marks nothing as sent.
    warn = due_warnings(percent, sent) if source == "plan" else []
    if source == "plan":
        sent_all["plan"] = sorted(set(sent) | {t for t in THRESHOLDS if percent >= t})
    readings.append([now.isoformat(timespec="seconds"), round(percent, 2), source])
    return ({"week_end": reset.isoformat(), "plan_at": plan_at, "sent": sent_all,
             "readings": others + readings}, warn, eta)


def status_body(state: dict, percent: float, label: str, eta: datetime | None, now: datetime,
                reset: datetime) -> str:
    lines = [MARKER, "### Usage watch", "",
             f"Max week: **{percent:.0f}%** used ({label}), checked {mel(now)} Melbourne time.",
             f"100% forecast: {mel(eta) if eta else 'not rising'}. Week resets {mel(reset)}."]
    if not plan_recent(state, now):
        reason = state.get("plan_error") or "unknown"
        try:
            since = f"since {mel(datetime.fromisoformat(state['plan_at']))}"
        except (KeyError, TypeError, ValueError):
            since = "never read this week"
        lines.append(f"Real usage unreadable {since} ({reason}), warnings off.")
    lines += ["Warnings at 70% and 90%, once per week each, from the real plan figure only.",
              f"<!-- usage-watch-state: {json.dumps(state)} -->"]
    return "\n".join(lines)
