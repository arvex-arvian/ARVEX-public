"""Office health check: late timers, failing runs and the newest successful Claude run.

Moved from scripts/office_health.py (#1772), which re-exports the names other code uses."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office_health_pr import hours, when  # noqa: E402
from office_health_rules import (  # noqa: E402
    CLAUDE_WORKFLOWS,
    FAIL_RATE,
    FAIL_RATE_MIN_RUNS,
    FAIL_STREAK,
    FAILED,
    LATE_FACTOR,
    OFFICE_WORKFLOWS,
    TIMERS,
)


def late_timers(last_runs: dict[str, datetime | None], now: datetime) -> tuple[list[str], list[str]]:
    """Timers that didn't fire: (workflows to start, lines for the report). Pure, for tests."""
    start, lines = [], []
    for wf, (minutes, startable) in TIMERS.items():
        last = last_runs.get(wf)
        if last is not None and now - last <= timedelta(minutes=minutes * LATE_FACTOR):
            continue
        since = f"last ran {hours(now - last)} ago" if last else "no run found"
        action = "starting it" if startable else "can't start it from here"
        lines.append(f"Timer late: {wf} runs every {hours(timedelta(minutes=minutes))}, {since}; {action}.")
        if startable:
            start.append(wf)
    return start, lines


# The groups HQ's MAP draws that a timer feeds (#1197). A timer that is off leaves its group at 0.
TIMER_GROUPS = {"office-release.yml": "OPERATIONS", "office-coo.yml": "OPERATIONS", "office-ideas.yml": "GROWTH"}


def off_workflows(last_runs: dict[str, datetime | None], now: datetime) -> list[dict]:
    """The group-feeding timers that are off: no run found, or silent for LATE_FACTOR intervals (the same
    test as late_timers). Each entry has the workflow file name and its group. Pure, for tests and hq_data."""
    off = []
    for wf, group in TIMER_GROUPS.items():
        last = last_runs.get(wf)
        if last is None or now - last > timedelta(minutes=TIMERS[wf][0] * LATE_FACTOR):
            off.append({"workflow": wf, "group": group})
    return off


def office_workflow(name: str) -> bool:
    """The office's own workflows. CI and the review desk on a PR go red when the PR is wrong,
    which is normal, so they don't count."""
    return name.startswith("Office") or name in OFFICE_WORKFLOWS


def failing_runs(runs: list[dict]) -> list[str]:
    """Report lines for office workflows failing again and again. runs are `gh run list` JSON, newest
    first. A usage-limit stop is the breaker's job, but it still shows here, since it costs work."""
    done = [r for r in runs if r.get("status") == "completed" and r.get("conclusion") not in ("skipped", "cancelled")
            and office_workflow(r.get("workflowName", ""))]
    lines = []
    by_workflow: dict[str, list[dict]] = {}
    for r in done:
        by_workflow.setdefault(r.get("workflowName", "?"), []).append(r)
    for name, rs in sorted(by_workflow.items()):
        streak = rs[:FAIL_STREAK]
        if len(streak) == FAIL_STREAK and all(r.get("conclusion") in FAILED for r in streak):
            links = ", ".join(r.get("url", str(r.get("databaseId", ""))) for r in streak)
            lines.append(f"Failing: {name} failed its last {FAIL_STREAK} runs ({links}).")
    failed = sum(1 for r in done if r.get("conclusion") in FAILED)
    if len(done) >= FAIL_RATE_MIN_RUNS and failed / len(done) > FAIL_RATE:
        lines.append(f"Failing: {failed} of {len(done)} office runs in the last 6 hours failed "
                     f"(target under {FAIL_RATE:.0%}).")
    return lines


def newest_claude_success(runs: list[dict]) -> datetime | None:
    """When the newest successful Claude run finished, from run dicts (workflowName, conclusion,
    updatedAt). None if there is none or the times can't be read, so every desk run stays busy."""
    times = []
    for r in runs:
        if r.get("workflowName") in CLAUDE_WORKFLOWS and r.get("conclusion") == "success":
            try:
                if (t := when(r.get("updatedAt"))) is not None:
                    times.append(t)
            except ValueError:
                continue
    return max(times, default=None)
