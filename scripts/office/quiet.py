"""Quiet hours."""

from __future__ import annotations

import re
from datetime import datetime, time
from zoneinfo import ZoneInfo

from .model import QUIET_OFF

_QUIET = re.compile(r"^(\w{3})-(\w{3})\s+(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})\s+(\S+)$")
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def quiet_hours(setting: str, now: datetime, overrides: list[datetime] = ()) -> str:
    """A note when now falls in the quiet hours, else "". setting looks like
    "Mon-Fri 09:00-17:00 Australia/Melbourne" (local time, so daylight saving is handled);
    "off" or empty turns quiet hours off. overrides are when Dilshan opened office-quiet-off
    issues: one opened on the same local day skips that day's quiet hours. A setting that
    can't be read counts as quiet, so a typo never spends usage Dilshan wanted to keep."""
    setting = setting.strip()
    if setting.lower() in ("", "off", "none"):
        return ""
    match = _QUIET.match(setting)
    try:
        first, last = _DAYS.index(match.group(1).lower()), _DAYS.index(match.group(2).lower())
        start, end = time(int(match.group(3)), int(match.group(4))), time(int(match.group(5)), int(match.group(6)))
        local = now.astimezone(ZoneInfo(match.group(7)))
        if start >= end:
            raise ValueError("the window can't cross midnight")
    except (AttributeError, ValueError, KeyError):
        return f"Paused: OFFICE_QUIET_HOURS {setting!r} can't be read, so nothing starts until it is fixed."
    days = range(first, last + 1) if first <= last else [*range(first, 7), *range(0, last + 1)]
    if local.weekday() in days and start <= local.time() < end:
        if any(o.astimezone(local.tzinfo).date() == local.date() for o in overrides):
            return ""
        return (f"Quiet hours ({setting}): nothing new starts until {end:%H:%M} local time. "
                f"To work through today, open an issue with the {QUIET_OFF} label.")
    return ""
