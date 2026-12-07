"""The usage watch's week-plan check (#1169): real figure, line and mode (moved out of scripts/usage_watch.py, #1773).

scripts/usage_watch.py re-exports the names here, so `usage_watch.<name>` keeps working.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage_pacer  # noqa: E402  (the line to 98% at the reset, #2289)
import usage_plan  # noqa: E402  (the week plan's over/under rules)
from usage_watch_week import MELBOURNE  # noqa: E402

RULES_FRESH_HOURS = 24  # a reading older than this, or a check older than this, is not acted on
WEEK_MISMATCH_HOURS = 2  # the plan's reset may differ from Monday 10:00 Melbourne by this much


def slot_key(now: datetime) -> str:
    """The latest 10:00 or 21:00 Melbourne check time that has passed, as "YYYY-MM-DD@10" or "@21"."""
    local = now.astimezone(MELBOURNE)
    if local.hour >= 21:
        return f"{local:%Y-%m-%d}@21"
    if local.hour >= 10:
        return f"{local:%Y-%m-%d}@10"
    return f"{local.date() - timedelta(days=1):%Y-%m-%d}@21"


def manual_reading(path: str, now: datetime) -> tuple[float, datetime, datetime | None] | None:
    """Dilshan's newest all-models reading (percent, read time, week reset) that is not from the future, or None."""
    try:
        with open(path, encoding="utf-8") as handle:
            rows = json.load(handle).get("readings")
    except (OSError, ValueError, AttributeError):
        return None
    best = None
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("pool") != "all":
            continue
        pct = row.get("pct")
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100:
            continue
        try:
            at = datetime.fromisoformat(str(row.get("at")).replace("Z", "+00:00"))
            reset = datetime.fromisoformat(str(row["reset"]).replace("Z", "+00:00")) if row.get("reset") else None
        except ValueError:
            continue
        if at.tzinfo is None or at > now or (reset is not None and reset.tzinfo is None):
            continue
        if best is None or at > best[1]:
            best = (float(pct), at, reset)
    return best


def real_figure(state: dict, now: datetime, plan: tuple[float, datetime | None] | None,
                manual: tuple[float, datetime, datetime | None] | None
                ) -> tuple[float, datetime, datetime | None, str] | None:
    """The newest real usage figure (percent, read time, week reset, source) under 24 hours old: the plan figure
    read now, else the last plan reading in the state, or Dilshan's manual one, whichever is newer. Never the
    dollar estimate."""
    found = []
    if plan:
        found.append((plan[0], now, plan[1], "plan"))
    else:
        for row in state.get("readings") or []:
            if len(row) == 3 and row[2] == "plan":
                try:
                    found.append((float(row[1]), datetime.fromisoformat(row[0]), None, "plan"))
                except (TypeError, ValueError):
                    continue
    if manual:
        found.append((manual[0], manual[1], manual[2], "manual"))
    this_week = usage_plan.week_start(now)  # a reading from before the rollover is last week's meter
    fresh = [f for f in found
             if timedelta(0) <= now - f[1] <= timedelta(hours=RULES_FRESH_HOURS) and f[1] >= this_week]
    return max(fresh, key=lambda f: f[1], default=None)


def pacer_anchor(path: str, now: datetime) -> tuple[datetime, float] | None:
    """The usage pacer's anchor from pacer.json (#2289), or None when it is missing, broken or not this week's."""
    try:
        with open(path, encoding="utf-8") as handle:
            return usage_pacer.anchor_of(json.load(handle), now)
    except (OSError, ValueError):
        return None


def evaluate_rules(state: dict, now: datetime, plan: tuple[float, datetime | None] | None,
                   manual: tuple[float, datetime, datetime | None] | None, enabled: bool,
                   anchor: tuple[datetime, float] | None = None) -> dict:
    """One week-plan check (#1169): actual vs line and the mode that follows. Plain arithmetic, no Claude.
    The line is the usage pacer's (#2289): straight to 98% at the reset from `anchor`, so HQ's pacer card, the
    round log and the boost measure the same gap. The mode is "off" (the rules do nothing) when the switch is off,
    no real figure under 24 hours old exists, or the figure's week isn't Monday 10:00 Melbourne to within 2 hours."""
    line = usage_pacer.target_at(now, anchor)
    rules = {"slot": slot_key(now), "at": now.isoformat(timespec="seconds"), "actual": None, "line": line,
             "drift": None, "mode": usage_plan.OFF, "source": None, "reason": "ok"}
    figure = real_figure(state, now, plan, manual)
    if figure is None:
        rules["reason"] = "no plan figure"
        return rules
    percent, _read_at, resets, source = figure
    rules.update(actual=round(percent, 2), drift=usage_plan.drift(percent, line), source=source)
    expected_end = usage_plan.week_start(now) + timedelta(days=7)
    if resets and abs(resets - expected_end) > timedelta(hours=WEEK_MISMATCH_HOURS):
        rules["reason"] = "week mismatch"
    elif not enabled:
        rules["reason"] = "rules switched off (OFFICE_USAGE_RULES)"
    else:
        rules["mode"] = usage_plan.mode(rules["drift"])
    return rules


def rules_due(state: dict, now: datetime) -> bool:
    """Check once per slot; while the last check was "off" try again every run, so a figure that comes back counts."""
    last = state.get("plan_rules")
    return not isinstance(last, dict) or last.get("slot") != slot_key(now) or last.get("mode") == usage_plan.OFF
