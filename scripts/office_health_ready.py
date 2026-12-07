"""Office health check: why an approved PR with a green Approval gate hasn't merged, read the way the mergers read it.

The merge queue (arvex/watch/merge_queue.py) and office-automerge.yml merge an approved PR once its "Approval gate"
status is green, CI is green on its head, it has `ready-to-merge` and it has no conflict. Nothing else holds them, so
no other check is read here. Counting every check (#1555) read the gate job's own context, which stays red after one
failed pull_request_target run, as "other checks failed" with no fix, and a job that never finishes ("Role on label")
as a silent wait, while #1548 and #1546 sat approved for hours."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office_health_rules import GREEN, NOT_MERGED_AFTER  # noqa: E402

READY = "ready-to-merge"
# Only the approver's verdict step (or the conflict fixer carrying an APPROVE) adds the label, and no safe fix
# re-adds it, so this reason is its own signal (office_health_state.signal_key) and its own ticket.
NO_LABEL = f"the approver's verdict step never added {READY}"
RUNNING = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "EXPECTED", "REQUESTED"}


def check_state(check: dict) -> str:
    """One statusCheckRollup entry as SUCCESS, FAILURE, PENDING and so on."""
    if check.get("__typename") == "CheckRun" or "conclusion" in check:
        return (check.get("conclusion") or check.get("status") or "PENDING").upper()
    return (check.get("state") or "PENDING").upper()


def is_ci(check: dict) -> bool:
    """A ci.yml job: "CI / test (...) (event)" as a commit status (Gitea), a check run of the CI workflow (GitHub).
    A "test (...)" job counts only when its workflow is CI or not given, so another workflow's test job can't pass."""
    name = str(check.get("context") or check.get("name") or "")
    workflow = check.get("workflowName")
    return name.startswith("CI / ") or workflow == "CI" or (not workflow and name.startswith("test ("))


def last_seen(check: dict) -> str:
    """The entry's last activity as an ISO string ("" if unknown), so the newest try of a job sorts last."""
    return max(str(check.get(k) or "") for k in ("startedAt", "createdAt", "completedAt"))


def ci_status(checks: list[dict]) -> str:
    """CI on the head: "red" if a job failed, "pending" while one runs, "green", or "none" when it hasn't run.
    Like the mergers, a cancelled try doesn't count and only the newest try of each job does."""
    newest: dict[str, dict] = {}
    for c in sorted((c for c in checks if is_ci(c) and check_state(c) != "CANCELLED"), key=last_seen):
        newest[str(c.get("context") or c.get("name") or "")] = c
    states = [check_state(c) for c in newest.values()]
    if not states:
        return "none"
    if any(st not in GREEN | RUNNING for st in states):
        return "red"
    return "pending" if any(st not in GREEN for st in states) else "green"


def hours(delta: timedelta) -> str:
    h = delta.total_seconds() / 3600
    return f"{h * 60:.0f} min" if h < 1 else f"{h:.1f} h"


def ready_blocker(checks: list[dict], labels: set[str], verdict_at: datetime | None,
                  now: datetime) -> tuple[str, str]:
    """(reason, fix) for an approved PR with a green gate and no conflict, or ("", "") while it still has time.
    The fix is a FIX_WORKFLOWS key, or "" when no safe one exists (the reason then becomes a ticket)."""
    ci = ci_status(checks)
    if ci == "red":
        return "approved, but CI failed on this commit", ""
    if verdict_at is None or now - verdict_at <= NOT_MERGED_AFTER:
        return "", ""
    waited = hours(now - verdict_at)
    if ci == "none":
        return f"approved, but CI has not run on this commit for {waited}", "ci"
    if ci == "pending":
        return f"approved, but CI is still pending after {waited}", ""
    # The auto-merge's first step swaps changes-requested for ready-to-merge on an approved head, even one with no
    # ready-to-merge yet (#835), so that comes first. Otherwise both mergers pick only PRs with ready-to-merge.
    if "changes-requested" in labels:
        return f"approved and green for {waited}, but still labelled changes-requested", "automerge"
    if READY not in labels:
        return f"approved and green for {waited}, but {NO_LABEL}, so nothing merges it", ""
    return f"approved and every check green for {waited}, not merged", "automerge"
