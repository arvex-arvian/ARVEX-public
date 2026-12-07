"""Model guard (#1562): OFFICE_MODEL stays Sonnet unless a dated window says otherwise.

Plain script, no Claude, run by the Delivery Lead every round but it reads the variable once a day. On 12 Nov the
Actions variable was still claude-opus-5-5 from the all-Opus window (6 to 9 Nov), so reviews and tests ran on Opus
for three days (Dilshan's rule, #1217: Opus only for hard work and the approver).

It only reads the variable and pushes ONE alert per wrong value. It never changes the value. The alert is said again
only after the variable was right in between, or changed to another wrong value.

DATED WINDOWS is the one place a temporary value is allowed (also named in docs/automation.md).
"""
from __future__ import annotations

import datetime as dt
import urllib.error

DEFAULT_MODEL = "claude-sonnet-5-5"
# (first day, last day, model), inclusive, Melbourne dates. Add a line for a new window; remove it after.
DATED_WINDOWS = [
    (dt.date(2026, 11, 6), dt.date(2026, 11, 9), "claude-opus-5-5"),  # all-Opus window, ALL_OPUS_UNTIL in office_model.py
]


def allowed(today: dt.date) -> set[str]:
    return {DEFAULT_MODEL} | {m for first, last, m in DATED_WINDOWS if first <= today <= last}


def check(call, push, log, state, today: dt.date) -> None:
    if state.get("model_checked") == today.isoformat():
        return
    try:
        value = (call("GET", "/actions/variables/OFFICE_MODEL") or {}).get("data", "").strip()
    except urllib.error.HTTPError as err:
        if err.code != 404:
            raise
        value = ""  # the variable is not set: that means Sonnet, not a failed read
    state["model_checked"] = today.isoformat()  # after the read, so a failed read is tried again next round
    if not value or value in allowed(today):  # unset means Sonnet
        state.pop("model_alerted", None)
        return
    if state.get("model_alerted") == value:
        return  # already said, no daily repeat
    state["model_alerted"] = value
    log(f"MODEL GUARD OFFICE_MODEL is {value!r}, expected {DEFAULT_MODEL}")
    push("ARVEX office model", f"OFFICE_MODEL is {value}, not {DEFAULT_MODEL}, and no dated window covers "
                               "today. Reviews and tests may be running on a stronger model than needed. "
                               "Change the variable or add a window in model_guard.py.")
