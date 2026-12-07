"""Claude spend and the budget note. read_budget, which calls gh, stays in scripts/office_manager.py."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

_COST = re.compile(r"^office-cost-(\d+)c-")


def spend(artifacts: list[dict], now: datetime, window: timedelta) -> float:
    """Estimated Claude spend in USD over the window, from the office-cost-<cents>c-...
    artifacts each role run uploads (see .github/actions/role)."""
    cents = 0
    for a in artifacts:
        match = _COST.match(a.get("name", ""))
        created = a.get("created_at")
        if match and created and now - datetime.fromisoformat(created.replace("Z", "+00:00")) <= window:
            cents += int(match.group(1))
    return cents / 100


def budget_note(spent_5h: float, spent_week: float, budget_5h: float, budget_week: float,
                stop_at: float = 0.85) -> str:
    """Why to stop starting work, or "" to go on. A budget of 0 means no limit."""
    for spent, budget, window in ((spent_5h, budget_5h, "5 hours"), (spent_week, budget_week, "7 days")):
        if budget and spent >= stop_at * budget:
            return (f"Paused: Claude spend in the last {window} is ${spent:.2f}, {spent / budget:.0%} of the "
                    f"${budget:g} budget (stops at {stop_at:.0%}). It resumes as older runs leave the window.")
    return ""
