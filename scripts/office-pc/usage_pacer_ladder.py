"""The usage pacer's step-up ladder (#2289, PR 2a): which step the office is on, worked out from the gap. Pure, no I/O.

Steps go up at more than 3 / 6 / 10 points behind the pacer line (the gap is the boost's own drift, to 2 decimals)
and down one step once less than 2 behind, at most one step
per check and at most one change every SPACING. With the pacer off (an estimate or a stale reading) the step is 0 at
once. Step 3 (DILSHAN at full too) is never allowed on weekdays 9:00-17:00 Melbourne: then the step is capped at 2.
A guard that applies (burn, disk, memory, battery, PRIVATE in use, office-paused) holds any step up, never a step down.

Step 1 acts through the usage watch's existing boost (the same line and the same 3 points). Step 2 changes nothing:
PRIVATE's runners can't be reached from DILSHAN yet. Step 3 opens DILSHAN's runners to full (usage_pacer_runners.py,
PR 2b). The boost doesn't follow the ladder yet: it ignores the guards, stops at 3 points (not 2) behind and acts on
readings up to 24 hours old; gating it on this step needs its own design (it runs on GitHub).
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

MELBOURNE = ZoneInfo("Australia/Melbourne")
UP_AT = (3.0, 6.0, 10.0)  # points behind for steps 1, 2 and 3
DOWN_UNDER = 2.0  # under this many points behind, one step down per check
SPACING = 600  # seconds: at most one step change per 10 minutes
TOP = len(UP_AT)
DILSHAN_STEP = 3  # the step that puts DILSHAN at full
WORK_HOURS = (9, 17)  # weekdays, Melbourne: DILSHAN stays light


def dilshan_light(now: datetime) -> bool:
    """True on weekdays from 9:00 up to 17:00 Melbourne, when DILSHAN stays light whatever the gap."""
    local = now.astimezone(MELBOURNE)
    return local.weekday() < 5 and WORK_HOURS[0] <= local.hour < WORK_HOURS[1]


def wanted(gap: float) -> int:
    """The step the gap alone asks for (gap negative = behind). More than 3 points behind, as the boost counts it
    (usage_plan.mode: exactly 3.00 under is still normal), so step 1 and the boost never disagree."""
    return sum(1 for points in UP_AT if gap < -points)


def saved(state: object) -> tuple[int, float | None]:
    """The saved step and when it last changed; anything odd is step 0, never changed."""
    if not isinstance(state, dict):
        return 0, None
    step, at = state.get("step"), state.get("changed_at")
    step = step if isinstance(step, int) and not isinstance(step, bool) and 0 <= step <= TOP else 0
    at = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None
    return step, at


def next_step(state: object, gap: float | None, on: bool, now: datetime, guards: list[str]) -> tuple[dict, str]:
    """The new ladder state {"step", "changed_at"} and the guard holding a step up ("" when none)."""
    step, changed = saved(state)
    epoch = now.timestamp()

    def to(new: int) -> dict:
        return {"step": new, "changed_at": epoch if new != step else changed}

    if not on or gap is None:  # no real, fresh reading: fail safe at once
        return to(0), ""
    cap = DILSHAN_STEP - 1 if dilshan_light(now) else TOP
    if step > cap:  # 9am on a weekday: DILSHAN back to light at once, whatever the spacing
        return to(cap), ""
    want = min(wanted(gap), cap)
    if want > step and guards:
        return to(step), guards[0]
    if changed is not None and 0 <= epoch - changed < SPACING:
        return to(step), ""
    if want > step:
        return to(step + 1), ""
    if gap > -DOWN_UNDER and step > 0:
        return to(step - 1), ""
    return to(step), ""
