"""Whether fresh_rounds.py may start work now (#1659): autopilot, quiet hours and the burn guard's pause.

Split out of fresh_rounds.py (#1779); it sits next to it on the office PC.
"""
from __future__ import annotations

import re
import urllib.error
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

QUIET_DEFAULT = "Mon-Fri 09:00-17:00 Australia/Melbourne"  # office-revise.yml's default for OFFICE_QUIET_HOURS
_QUIET = re.compile(r"^(\w{3})-(\w{3})\s+(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})\s+(\S+)$")
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _when(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def quiet(setting: str, now: float, overrides: list[float] = ()) -> str:
    """office_manager.quiet_hours (not on the office PC) in short: a note when `now` is in the quiet hours, else "".
    An office-quiet-off issue opened the same local day lifts them; a setting that can't be read counts as quiet.
    tests/test_office_pc_fresh_rounds.py checks that both give the same answer."""
    setting = setting.strip()
    if setting.lower() in ("", "off", "none"):
        return ""
    match = _QUIET.match(setting)
    try:
        first, last = _DAYS.index(match.group(1).lower()), _DAYS.index(match.group(2).lower())
        start, end = (int(match.group(3)), int(match.group(4))), (int(match.group(5)), int(match.group(6)))
        zone = ZoneInfo(match.group(7))
        if not start < end <= (23, 59) or max(start[1], end[1]) > 59:  # (hour, minute) within one day
            raise ValueError("not a window within one day")
    except (AttributeError, ValueError, KeyError):
        return f"OFFICE_QUIET_HOURS {setting!r} can't be read"
    local = datetime.fromtimestamp(now, timezone.utc).astimezone(zone)
    days = range(first, last + 1) if first <= last else [*range(first, 7), *range(0, last + 1)]
    if local.weekday() in days and start <= (local.hour, local.minute) < end:
        if any(datetime.fromtimestamp(o, timezone.utc).astimezone(zone).date() == local.date() for o in overrides):
            return ""
        return f"quiet hours ({setting})"
    return ""


def paused(call, now: float) -> str:
    """Why the office starts no fix or conflict rounds now, or "": the switches office-revise and office-conflicts obey.
    Their dollar budgets are 0 in the workflows, so the live spend stop is the burn guard's office-paused ticket."""
    def var(name: str, default: str = "") -> str:
        try:
            return (call("GET", f"/actions/variables/{name}") or {}).get("data") or default
        except urllib.error.HTTPError as err:
            if err.code == 404:  # a variable that isn't set
                return default
            raise

    if not var("OFFICE_AUTOPILOT").strip().lower().startswith("true"):  # as in the workflows: unset is off
        return "autopilot is off"
    owner = var("OFFICE_OWNER", "dilshan")
    lifts = call("GET", "/issues?state=open&type=issues&labels=office-quiet-off&limit=50")
    lifted = [_when(i["created_at"]) for i in lifts if (i.get("user") or {}).get("login") == owner]
    note = quiet(var("OFFICE_QUIET_HOURS", QUIET_DEFAULT), now, lifted)
    if note:
        return note
    if call("GET", "/issues?state=open&type=issues&labels=office-paused&limit=1"):
        return "the burn guard's office-paused ticket is open"
    return ""
