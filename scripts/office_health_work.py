"""Office health check: an overdue release, idle capacity, and which fixers and review desks to start.

Moved from scripts/office_health.py (#1772), which re-exports the names other code uses."""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office_health_pr import PrState, hours, when  # noqa: E402
from office_health_rules import FAILED, RELEASE_OVERDUE_AFTER, UNBLOCK_WORKFLOWS, UNUSED_SHARE  # noqa: E402


def release_overdue(tag: str, published: datetime | None, due: datetime | None, release_pr: PrState | None,
                    last_run: dict | None, now: datetime) -> list[str]:
    """A report line when a release is due but stalled, or none. due: when the weekly release became due
    (scripts/release_due.py's due_at, #2298), None if none is due: a red nightly or a week with no merges
    never makes a release late. release_pr: the open release/* PR. last_run: the newest
    Release run (status, conclusion, url). Pure, for tests."""
    if due is None or published is None or now - max(published, due) <= RELEASE_OVERDUE_AFTER:
        return []
    if last_run and last_run.get("status") != "completed":
        return []  # a release is being made
    if release_pr is not None and not release_pr.reasons:
        return []  # a release PR is on its way through review
    if release_pr is not None:
        why = f"release PR #{release_pr.number} is stuck: {', '.join(release_pr.reasons)}"
    elif last_run and last_run.get("conclusion") in FAILED:
        why = f"the last Release run failed ({last_run.get('url', '?')})"
    elif last_run is None:
        why = "no Release run found"
    else:
        why = "no release PR is open and no Release run is going"
    return [f"Release overdue: the weekly release has been due for {hours(now - due)}, after {tag}, and no new "
            f"release; {why}."]


def idle_capacity(plan: dict | None, stuck_prs: int) -> list[str]:
    """Report lines when the office could be doing more than it is, from the manager's plan."""
    if not plan or plan.get("paused"):
        return []  # quiet hours, the budget or a pause: idle on purpose
    lines = []
    free, ready, started = plan.get("free_slots", 0), plan.get("ready", 0), plan.get("started", 0)
    if free > started and ready > started:
        lines.append(f"Idle: {free - started} developer slots free while {ready - started} ready tickets wait.")
    if plan.get("merge_first") and ready > started:
        # Not idle on purpose: developers wait while tickets are ready (#624).
        lines.append(f"Idle: merge first holds {ready - started} ready tickets: {plan.get('open_prs', 0)} PRs open, "
                     f"{plan.get('dev_prs', plan.get('open_prs', 0))} waiting on a developer, {stuck_prs} stuck. "
                     "Starting the fix rounds and the conflict fixer.")
    elif plan.get("merge_first"):
        lines.append(f"Merge first holds new tickets: {plan.get('open_prs', 0)} PRs open, "
                     f"{stuck_prs} stuck, no ready tickets waiting.")
    budget, spent = plan.get("budget_5h", 0), plan.get("spent_5h", 0)
    # Only ready tickets could use the budget; a stuck PR needs a merge or a fixer.
    if budget and ready > started and spent < UNUSED_SHARE * budget:
        lines.append(f"Plan usage unused: ${spent:.2f} of the ${budget:g} 5-hour budget spent while work waits.")
    return lines


def looping_tickets(plan: dict | None) -> list[str]:
    """One line per ticket the manager released twice with no new PR and now leaves in review (#2274)."""
    looping = (plan or {}).get("looping")
    if not isinstance(looping, list):
        return []
    return [f"Looping: #{t['number']} {t.get('title', '')} was released from review twice with no new PR; "
            "it waits in review for a person." for t in looping if isinstance(t, dict) and "number" in t]


def unblock_workflows(lines: list[str]) -> list[str]:
    """The workflows to start now because developers sit idle behind the merge-first cap."""
    return list(UNBLOCK_WORKFLOWS) if any(line.startswith("Idle: merge first") for line in lines) else []


def desk_is_stale_failure(run: dict, newest_success: datetime | None) -> bool:
    """True for a desk run that finished with a failure before the newest successful Claude run:
    the usage stop that killed it is over. Anything else (running, queued, successful, cancelled,
    failed after the success, or no known success time) is not."""
    if newest_success is None or run.get("status") != "completed" or run.get("conclusion") not in FAILED:
        return False
    try:
        finished = when(run.get("updatedAt"))
    except ValueError:
        return False
    return finished is not None and finished < newest_success


def reviews_to_start(states: list[PrState], recent: list[dict] | None, plan: dict | None = None,
                     newest_success: datetime | None = None) -> list[int]:
    """PRs to send to the review desk: no verdict for a while, and no desk run on them lately.
    recent None (unknown) starts none, so an API hiccup never doubles a review. Nothing
    starts while the office is paused (quiet hours, the budget, a pause), like the fix rounds, or
    when the manager left no plan, so a failed manager step fails closed. A desk run counts as busy
    unless it is a stale failure (see desk_is_stale_failure); with no newest_success every run is busy."""
    if recent is None or plan is None or plan.get("paused"):
        return []
    busy = {int(m.group(1)) for r in recent if not desk_is_stale_failure(r, newest_success)
            if (m := re.search(r"PR #(\d+)\b", r.get("displayTitle") or ""))}
    return [s.number for s in states if "review" in s.fixes and s.number not in busy]
