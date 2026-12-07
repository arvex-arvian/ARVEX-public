"""HQ USAGE tab (#1168, #1169): the week plan's day and line, and the latest reading of each weekly pool. Pure, no
network; scripts/hq_data.py reads Gitea and re-exports these names (moved here in #1772)."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage_pacer  # noqa: E402  (#2289: the straight line to 98% and the pacer's reading rules)
import usage_plan  # noqa: E402  (the week plan's line and rules)
import usage_watch  # noqa: E402  (the usage watch's reading rules and state comment)

MELBOURNE = ZoneInfo("Australia/Melbourne")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# The week usage plan (#1166) lives in usage_plan.py (#1169): the running total to stay under at each 10 am, the
# 2% a weekday kept for Dilshan's job, and the office's own share of a day.
USAGE_LINE = usage_plan.TOTALS
DAY_JOB_PCT = usage_plan.DAY_JOB_PCT
OFFICE_PER_DAY = usage_plan.OFFICE_PER_DAY
USAGE_READINGS = "dilshans-requests/usage/readings.json"  # rows from Dilshan's /usage screenshots: at, pool, pct, reset
POOLS = ("all", "fable")
STEP_FRESH = timedelta(minutes=30)  # the Delivery Lead writes its pacer step every 10-minute round


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def usage_day(now: datetime) -> dict:
    """Which 10 am to 10 am day of the usage week it is, and the running total to stay under by its end."""
    start = usage_plan.week_start(now)
    index = next((i for i in range(7) if now < usage_plan.day_end(start, i)), 6)  # wall-clock days: DST-safe
    ends = usage_plan.day_end(start, index)
    return {"day": index + 1, "line_pct": USAGE_LINE[index], "line": list(USAGE_LINE),
            "ends_at": ends.isoformat(timespec="minutes"), "ends": f"{DAYS[ends.weekday()]} 10 am"}


def _stamp(value: object) -> datetime | None:
    """An ISO time with a zone as an aware datetime, else None (a naive or odd value is not trusted)."""
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else None


def screenshot_readings(root: Path) -> list[dict]:
    """The committed screenshot readings that are usable: a known pool, a percent from 0 to 100, a read time.
    Anything else is skipped, so one bad row never hides the rest."""
    try:
        rows = json.loads(_read(root / USAGE_READINGS)).get("readings")
    except (ValueError, AttributeError):
        return []
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("pool") not in POOLS:
            continue
        pct, at, reset = row.get("pct"), _stamp(row.get("at")), _stamp(row.get("reset"))
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100 or at is None:
            continue
        out.append({"pool": row["pool"], "pct": float(pct), "at": at, "reset": reset, "source": "screenshot"})
    return out


def pool_reading(candidates: list[dict], now: datetime) -> dict | None:
    """The reading to show for one pool. Real ones (plan, screenshot) beat the estimate, then the newest wins.
    A reading is dropped when it is from the future or its week has already reset: that figure is last week's."""
    live = [c for c in candidates if c["at"] <= now and (c["reset"] is None or c["reset"] > now)]
    real = [c for c in live if c["source"] != "estimate"]
    pick = max(real or live, key=lambda c: c["at"], default=None)
    if pick is None:
        return None
    eta = pick.get("forecast")
    return {"pct": round(pick["pct"], 1), "source": pick["source"], "read_at": pick["at"].isoformat(timespec="minutes"),
            "reset_at": pick["reset"].isoformat(timespec="minutes") if pick["reset"] else None,
            "forecast_at": eta.isoformat(timespec="minutes") if eta else None}


def watch_candidates(state: dict) -> list[dict]:
    """The all-models readings in the usage watch's state comment (usage_watch.py): the newest plan figure and the
    newest office-only estimate, each with the 100% forecast of its own source."""
    reset = _stamp(state.get("week_end"))
    readings = []
    for row in state.get("readings") if isinstance(state.get("readings"), list) else []:
        at = _stamp(row[0]) if isinstance(row, list) and len(row) == 3 else None
        if at and isinstance(row[1], (int, float)) and not isinstance(row[1], bool) and row[2] in ("plan", "estimate"):
            readings.append((at, float(row[1]), row[2]))
    out = []
    for source in ("plan", "estimate"):
        mine = sorted(r for r in readings if r[2] == source)
        if mine:
            at, pct, _ = mine[-1]
            eta = usage_watch.forecast([[a.isoformat(), p] for a, p, _s in mine], at, pct)
            out.append({"pool": "all", "pct": pct, "at": at, "reset": reset, "source": source, "forecast": eta})
    return out


def plan_rules_view(state: dict | None) -> dict | None:
    """What the page shows of the week-plan check (#1169): actual, line, drift, mode, reason and when. None when
    there is no usable check yet; a number or mode that isn't one is dropped rather than shown."""
    rules = state.get("plan_rules") if isinstance(state, dict) else None
    if not isinstance(rules, dict) or rules.get("mode") not in (usage_plan.NORMAL, usage_plan.NO_IDEAS,
                                                                  usage_plan.ESSENTIAL, usage_plan.BOOST,
                                                                  usage_plan.OFF):
        return None

    def number(value: object) -> float | None:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    reason = rules.get("reason")
    return {"mode": rules["mode"], "actual": number(rules.get("actual")), "line": number(rules.get("line")),
            "drift": number(rules.get("drift")), "reason": reason[:80] if isinstance(reason, str) else "",
            "checked_at": rules["at"] if isinstance(rules.get("at"), str) else None}


def pacer_anchor(root: Path, now: datetime) -> tuple[datetime, float] | None:
    """The usage pacer's anchor from the committed pacer.json (#2289), or None when it is missing or not usable."""
    try:
        return usage_pacer.anchor_of(json.loads(_read(root / usage_pacer.ANCHOR_FILE)), now)
    except ValueError:
        return None


def pacer_step(path: Path | None, now: datetime) -> dict:
    """The Delivery Lead's ladder step (#2289) from its usage-pacer.json: {"step", "held_by", "step_at"}. Missing,
    broken or older than STEP_FRESH: step None, and the card says it doesn't know. Only known guard names pass."""
    unknown = {"step": None, "held_by": None, "step_at": None}
    try:
        data = json.loads(_read(path)) if path else None
    except ValueError:
        return unknown
    if not isinstance(data, dict) or data.get("v") != 1:
        return unknown
    step, at = data.get("step"), usage_pacer._when(data.get("at"))
    if not isinstance(step, int) or isinstance(step, bool) or not 0 <= step <= 3 or at is None \
            or not timedelta(0) <= now - at <= STEP_FRESH:
        return unknown
    held = data.get("held_by")
    return {"step": step, "held_by": held if held in usage_pacer.GUARDS else None,
            "step_at": at.isoformat(timespec="minutes")}


def usage(now: datetime, readings: list[dict], watch_state: dict | None = None, root: Path | None = None,
          step_file: Path | None = None) -> dict:
    """The USAGE tab's data. The page works out the day, the gap to the line and the light itself, so they stay
    right between refreshes. A pool with no usable reading is None: the page says "no reading yet", never 0%."""
    local = now.astimezone(MELBOURNE)
    day = usage_day(now)
    candidates = list(readings) + (watch_candidates(watch_state) if watch_state else [])
    weekdays = min(day["day"], 5)  # the Mon to Fri 10 am days so far, today's included
    pools = {pool: pool_reading([c for c in candidates if c["pool"] == pool], now) for pool in POOLS}
    pacer = usage_pacer.view(now, pools["all"], pacer_anchor(root, now) if root else None)
    if step_file is not None:  # the round's ladder; the hourly refresh may be up to an hour behind it
        pacer.update(pacer_step(step_file, now))
    return {"day": day["day"], "weekday": DAYS[local.weekday()], "line": list(USAGE_LINE), "ends_at": day["ends_at"],
            "day_job": {"per_weekday": DAY_JOB_PCT, "weekdays": weekdays, "total": DAY_JOB_PCT * weekdays},
            "office_per_day": dict(OFFICE_PER_DAY), "rules": plan_rules_view(watch_state), "pools": pools,
            "pacer": pacer}
