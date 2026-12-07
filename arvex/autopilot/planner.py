"""The autopilot's daily planner (#977): which jobs run today, and why, from plain rules.

At ARVEX_AUTOPILOT_PLAN_AT (07:00), or on the first check after it, the autopilot skill makes today's plan
and keeps it in `data/autopilot/plans/<date>.json`. The routine asks it before each slot (its budget hook),
so a job the plan holds back is skipped for that slot. Before today's plan is made, every job may run.

The rules, in order:
1. A job Dilshan said to skip today ("skip the Short today") doesn't run.
2. More than BUSY_OKS items waiting for his OK: nothing new today (no Short, no niche scan, no character
   videos); the checks that look after buyers still run, and the plan says to clear the OKs first.
3. "Make two Shorts today" asks for extra Shorts (at most MAX_SHORTS_TODAY); the skill starts them one at a
   time when nothing else is running.

The design note's optional Claude call to reorder the plan, and the budget and sales inputs (#962, #964),
are left for later: the rules' plan always stands on its own, so nothing depends on them.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from datetime import time as dtime
from pathlib import Path

from .routine import spoken_name

log = logging.getLogger(__name__)

PLAN_AT = dtime(7, 0)
BUSY_OKS = 5  # more than this many waiting items means nothing new today
# jobs that make new things, held back while OKs pile up
NEW_WORK = ("short", "niche_scan", "character_short", "weekly_shorts", "daily_short_1", "daily_short_2")
MAX_SHORTS_TODAY = 3


@dataclass
class DayPlan:
    day: str  # "2026-10-28"
    skip: dict[str, str] = field(default_factory=dict)  # job key -> plain reason
    shorts: int = 0  # Shorts asked for today on top of the schedule's
    note: str = ""  # one line for Dilshan, such as "Clear the 6 OKs first."

    def allows(self, key: str) -> bool:
        return key not in self.skip


def make_plan(day: date, waiting_oks: int, skip_today: dict[str, str] | None = None,
              shorts: int = 0) -> DayPlan:
    """Today's plan from the rules. `skip_today` holds what Dilshan said to skip, with its reason."""
    plan = DayPlan(day.isoformat(), dict(skip_today or {}), min(max(shorts, 0), MAX_SHORTS_TODAY))
    if waiting_oks > BUSY_OKS:
        for key in NEW_WORK:
            plan.skip.setdefault(key, f"{waiting_oks} things wait for your OK")
        plan.shorts = 0
        plan.note = f"Clear the {waiting_oks} things waiting for your OK first."
    return plan


def plan_at(raw: str) -> dtime:
    """`ARVEX_AUTOPILOT_PLAN_AT`: HH:MM, default 07:00. Anything else is the default, with one log line."""
    raw = raw.strip()
    if not raw:
        return PLAN_AT
    try:
        return dtime.fromisoformat(raw)
    except ValueError:
        log.warning("ARVEX_AUTOPILOT_PLAN_AT must look like 07:00; using 07:00.")
        return PLAN_AT


def plan_path(folder: Path, day: date) -> Path:
    return folder / f"{day.isoformat()}.json"


class BadPlan(ValueError):
    """A plan file field with the wrong type; the message names the field and what it should be."""


def plan_from(raw: object) -> DayPlan:
    """A DayPlan from a saved file's JSON, checking each field's type (G#691). Unknown fields are ignored."""
    if not isinstance(raw, dict):
        raise BadPlan("the file must hold one JSON object")
    day = raw.get("day")
    if not isinstance(day, str):
        raise BadPlan("'day' must be a date like 2026-10-28")
    try:
        date.fromisoformat(day)
    except ValueError:
        raise BadPlan("'day' must be a date like 2026-10-28") from None
    skip = raw.get("skip", {})
    if not isinstance(skip, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in skip.items()):
        raise BadPlan("'skip' must map job names to reasons, both text")
    shorts = raw.get("shorts", 0)
    if isinstance(shorts, bool) or not isinstance(shorts, int) or not 0 <= shorts <= MAX_SHORTS_TODAY:
        raise BadPlan(f"'shorts' must be a whole number from 0 to {MAX_SHORTS_TODAY}")
    note = raw.get("note", "")
    if not isinstance(note, str):
        raise BadPlan("'note' must be text")
    return DayPlan(day, dict(skip), shorts, note)


def load_plan(folder: Path, day: date) -> DayPlan | None:
    """Today's saved plan, or None when there is none yet or it can't be read."""
    path = plan_path(folder, day)
    try:
        plan = plan_from(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except BadPlan as exc:
        log.warning("Today's autopilot plan %s has a bad field: %s. Making a new one.", path.name, exc)
        return None
    except (OSError, ValueError) as exc:
        log.warning("Today's autopilot plan could not be read (%s); making a new one.", type(exc).__name__)
        return None
    return plan if plan.day == day.isoformat() else None


def save_plan(folder: Path, plan: DayPlan) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{plan.day}.json"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(plan), indent=1), encoding="utf-8")
    os.replace(tmp, path)


def asked_path(folder: Path, day: date) -> Path:
    return folder / f"{day.isoformat()}.asked.json"


def load_asked(folder: Path, day: date) -> tuple[dict[str, str], int]:
    """What Dilshan said about today before the plan was made (skips, extra Shorts), so a restart keeps it (G#413).
    Nothing saved, another day's file or a broken one reads as nothing said."""
    try:
        raw = json.loads(asked_path(folder, day).read_text(encoding="utf-8"))
        skips, shorts = raw["skips"], raw["shorts"]
        if raw.get("day") != day.isoformat() or not isinstance(skips, dict) or not isinstance(shorts, int):
            return {}, 0
        return {str(k): str(v) for k, v in skips.items()}, min(max(shorts, 0), MAX_SHORTS_TODAY)
    except FileNotFoundError:
        return {}, 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        log.warning("What you said about today's plan could not be read (%s).", type(exc).__name__)
        return {}, 0


def save_asked(folder: Path, day: date, skips: dict[str, str], shorts: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = asked_path(folder, day)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"day": day.isoformat(), "skips": skips, "shorts": shorts}, indent=1),
                   encoding="utf-8")
    os.replace(tmp, path)


def plan_line(plan: DayPlan | None, scheduled: list[str], now: datetime, at: dtime) -> str:
    """"What's today's plan?" in one line."""
    if plan is None:
        when = f"{at.hour % 12 or 12}{f':{at.minute:02d}' if at.minute else ''} {'AM' if at.hour < 12 else 'PM'}"
        return f"Today's plan isn't made yet; I make it at {when}. Until then every job runs on its schedule."
    running = [k for k in scheduled if plan.allows(k)]
    parts = []
    if running:
        parts.append("Today: " + ", ".join(spoken_name(k) for k in running) + ".")
    else:
        parts.append("Nothing runs today.")
    for key, why in plan.skip.items():
        parts.append(f"No {_bare(key)}: {why}.")
    if plan.shorts:
        parts.append(f"{plan.shorts} extra Short{'s' if plan.shorts != 1 else ''} asked for.")
    if plan.note:
        parts.append(plan.note)
    return " ".join(parts)


def _bare(key: str) -> str:
    """"Short" for "the Short", "niche scan" for "the niche scan"."""
    name = spoken_name(key)
    return name[4:] if name.startswith("the ") else name
