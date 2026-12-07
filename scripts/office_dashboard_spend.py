"""The office dashboard's Claude spend and weekly plan reading (#1711). Moved out of scripts/office_dashboard.py,
which re-exports every name here. plan_from_file() adds to the WARNINGS list on that module, where tests patch it."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from office_dashboard_base import _COST, dash, day_label, day_start, group_of, hour_label, mel, nice, week_start, when

# Optional, next to the data file: a measured weekly plan figure. Without it the pages say "not checked".
PLAN_READING = "plan-reading.json"
PLAN_FRESH = timedelta(hours=24)


def plan_used(raw: object, now: datetime) -> dict | None:
    """The measured weekly plan percent, or None, which the pages show as "not checked" (#1411).

    `raw` is {"percent": 45, "checked_at": "<ISO time with offset>"}. A reading from over a day ago, from
    before this plan week, or of the wrong shape counts as no reading: an old number must not pass as today's.
    The dollars in spend() never feed this: they are the office's own estimate, not the plan meter."""
    if not isinstance(raw, dict):
        return None
    percent = raw.get("percent")
    if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not 0 <= percent <= 100:
        return None
    try:
        checked = when(raw.get("checked_at"))
        fresh = checked is not None and max(week_start(now), now - PLAN_FRESH) <= checked <= now + timedelta(minutes=5)
    except (AttributeError, TypeError, ValueError):  # not a string, not a time, or a time with no offset
        return None
    return {"percent": percent, "checked_at": checked.isoformat(), "checked": mel(checked)} if fresh else None


def plan_from_file(path: Path, now: datetime) -> dict | None:
    """plan_used() of the optional plan reading file. A missing file is silent, but one that is there and still
    ignored adds a warning, so "not checked" never hides a broken writer (handbook lesson 15)."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))  # -sig: PowerShell may write a byte-order mark
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as err:
        dash().WARNINGS.append(f"the weekly plan reading in {path.name} was ignored: it can't be read "
                               f"({type(err).__name__}).")
        return None
    used = plan_used(raw, now)
    if used is None:
        dash().WARNINGS.append(f"the weekly plan reading in {path.name} was ignored: it is over a day old, from "
                               'before this plan week, or not {"percent": 0-100, "checked_at": "<ISO time with '
                               'offset>"}.')
    return used


QUEUE_STATUS = Path(__file__).resolve().parent.parent / "data" / "office_queue.json"  # the alarm's (#1593)
QUEUE_FRESH = timedelta(hours=3)  # the alarm checks hourly; older than this it has stopped


def queue_line(path: Path, now: datetime) -> str | None:
    """ "queue: 4 ready, refill: ok" or "queue: 0 ready, refill: dry since Tue 27 Oct, 8:25pm" from the file the
    office alarm's top-up writes. None when there is no file; a file that is old or broken says it can't tell."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        ready, at = raw["ready"], when(raw["at"])
        since = when(raw["dry_since"]) if raw.get("dry_since") else None
        if isinstance(ready, bool) or not isinstance(ready, int) or at is None or now - at > QUEUE_FRESH:
            raise ValueError("old or odd")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "queue: refill not checked (the top-up's status is old or unreadable)"
    return f"queue: {ready} ready, refill: " + (f"dry since {mel(since)}" if since else "ok")


def spend(artifacts: list[dict], now: datetime, settings: dict) -> dict:
    """Estimated Claude spend in USD from the office-cost artifacts each role run uploads."""
    rows = []
    for a in artifacts:
        match, created = _COST.match(a.get("name", "")), when(a.get("created_at"))
        if match and created:
            rows.append((created, int(match.group(1)) / 100, match.group(2)))

    def total(since: datetime) -> float:
        return round(sum(usd for t, usd, _ in rows if t >= since), 2)

    by_day = [{"day": day_label(day_start(now, d)),
               "usd": round(sum(usd for t, usd, _ in rows if day_start(now, d) <= t < day_start(now, d - 1)), 2)}
              for d in range(6, -1, -1)]
    hour0 = now.replace(minute=0, second=0, microsecond=0)
    by_hour = [{"hour": hour_label(hour0 - timedelta(hours=h)),
                "usd": round(sum(usd for t, usd, _ in rows
                                 if hour0 - timedelta(hours=h) <= t < hour0 - timedelta(hours=h - 1)), 2)}
               for h in range(23, -1, -1)]
    day_ago = now - timedelta(hours=24)
    roles: Counter[str] = Counter()
    groups: Counter[str] = Counter()
    for t, usd, role in rows:
        if t >= day_ago:
            roles[role] += usd
            groups[group_of(role)] += usd
    reset = week_start(now)
    return {
        "last_5h": total(now - timedelta(hours=5)), "today": total(day_start(now)),
        "since_reset": total(reset), "rolling_7d": total(now - timedelta(days=7)),
        "week_reset": mel(reset), "next_reset": mel(reset + timedelta(days=7)),
        "budget_week": settings.get("budget_week", 0), "budget_5h": settings.get("budget_5h", 0),
        "stop_at": settings.get("stop_at", 0.85), "plan_used": None,
        "by_day": by_day, "by_hour": by_hour,
        "by_group_24h": {g: round(v, 2) for g, v in groups.most_common()},
        "by_role_24h": [{"role": nice(r), "usd": round(v, 2)}
                        for r, v in roles.most_common(12)],
    }
