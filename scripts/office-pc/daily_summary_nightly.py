"""The daily summary's line for last night's full test run (#2338).

nightly_guard.py saves the newest finished nightly run to nightly_result.json (`at` finish epoch, `passed`, `jobs`,
`ticket`) before it calls Gitea, because Gitea's own record can vanish when a merge to main swaps the schedule.
A result over 24 h old means last night's run did not happen. Only a time, a job count and a ticket number go out.
"""
from __future__ import annotations

import time

LABEL = "Last night's full run"
FRESH = 24 * 3600  # the nightly runs once a day at 12:30am


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def nightly_line(result: dict | None, now: float) -> tuple[str, str]:
    """(state, text) from nightly_result.json, or "unknown" when it is missing or odd."""
    at, passed = (result or {}).get("at"), (result or {}).get("passed")
    if not isinstance(at, (int, float)) or isinstance(at, bool) or not isinstance(passed, bool) or not 0 < at <= now:
        return "unknown", f"{LABEL}: unknown."
    if now - at > FRESH:
        return "dilshan", f"{LABEL}: did not run: needs Dilshan."
    when = time.strftime("%H:%M", time.localtime(at))
    if passed:
        jobs = _int(result.get("jobs"))
        return "ok", f"{LABEL}: passed at {when}" + (f", {jobs} jobs." if jobs else ".")
    ticket = _int(result.get("ticket"))
    if ticket:
        return "done", f"{LABEL}: failed at {when}: ticket #{ticket} is first in the queue."
    return "dilshan", f"{LABEL}: failed at {when}: needs Dilshan."
