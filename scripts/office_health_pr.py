"""Office health check: one PR's state, why an open PR hasn't merged, the PR pile lines, and the small time helpers.

Moved from scripts/office_health.py (#1772), which re-exports the names other code uses."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office_health_ready import check_state, hours, ready_blocker  # noqa: E402, F401  (hours: other code imports it here)
from office_health_rules import (  # noqa: E402
    _APPROVE,
    BOTS,
    GATE,
    NO_PUSH_AFTER,
    NO_VERDICT_AFTER,
)


@dataclass
class PrState:
    number: int
    title: str
    reasons: list[str] = field(default_factory=list)
    fixes: set[str] = field(default_factory=set)
    age: timedelta = timedelta(0)


def when(stamp: str | None) -> datetime | None:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None


def verdict_on(comments: list[dict], head: str) -> tuple[str, datetime | None]:
    """The approver's verdict on this exact head commit, the way the approval gate reads it:
    "approve", "changes", or "" when the approver hasn't reviewed this commit."""
    found = [c for c in comments
             if (c.get("author") or {}).get("login", "") in BOTS
             and (c.get("body") or "").startswith("### approver")
             and f"Reviewed: {head}" in [line.rstrip() for line in (c.get("body") or "").split("\n")]]
    if not found:
        return "", None
    last = found[-1]
    lines = [line.rstrip() for line in (last.get("body") or "").replace("\r", "").split("\n")
             if line.startswith("VERDICT:")]
    verdict = lines[-1] if lines else ""
    approved = bool(_APPROVE.fullmatch(verdict)) and "CHANGES REQUESTED" not in verdict
    return ("approve" if approved else "changes"), when(last.get("createdAt"))


def gate_status(checks: list[dict]) -> tuple[str, datetime | None]:
    """The Approval gate status on the head commit and when it was set, or ("", None) if none."""
    for c in checks:
        if c.get("context") == GATE or c.get("name") == GATE:
            return check_state(c), when(c.get("startedAt") or c.get("createdAt"))
    return "", None


def head_pushed_at(pr: dict) -> datetime | None:
    commits = pr.get("commits") or []
    return when(commits[-1].get("committedDate")) if commits else None


def pr_state(pr: dict, now: datetime) -> PrState:
    """Why one open PR hasn't merged, and which safe fixes would move it. Pure, for tests."""
    s = PrState(pr["number"], pr.get("title", ""), age=now - (when(pr.get("createdAt")) or now))
    if pr.get("isDraft"):
        return s
    labels = {label["name"] for label in pr.get("labels", [])}
    head = pr.get("headRefOid", "")
    verdict, verdict_at = verdict_on(pr.get("comments") or [], head)
    pushed = head_pushed_at(pr) or when(pr.get("updatedAt")) or now
    if pr.get("mergeable") == "CONFLICTING" or "merge-conflict" in labels:
        s.reasons.append("merge conflict")
    if verdict == "approve":
        checks = pr.get("statusCheckRollup") or []
        gate, gate_at = gate_status(checks)
        if gate != "SUCCESS":
            s.reasons.append(f"approved, but the Approval gate is {gate.lower() or 'missing'}")
            # Only when the gate was set before the verdict (or never), so a gate that
            # re-read this verdict and still disagrees isn't restarted every run.
            if gate_at is None or verdict_at is None or gate_at < verdict_at:
                s.fixes.add("gate")
        elif "merge conflict" not in s.reasons:
            reason, fix = ready_blocker(checks, labels, verdict_at, now)
            s.reasons += [reason] if reason else []
            s.fixes |= {fix} if fix else set()
    elif verdict == "changes" or "changes-requested" in labels:
        if now - pushed > NO_PUSH_AFTER:
            s.reasons.append(f"changes requested, no new push for {hours(now - pushed)}")
    elif now - pushed > NO_VERDICT_AFTER:
        s.reasons.append(f"no approver verdict on the newest commit for {hours(now - pushed)}")
        # A conflicted PR is reviewed too once its head has waited this long (#998): the conflict fixer
        # retries only when main moves, so a PR it can't fix would never get a verdict. The desk counts
        # a conflict as a blocker, so the PR goes back for changes instead of waiting unseen.
        s.fixes.add("review")
    return s


def pile_report(states: list[PrState]) -> list[str]:
    """The "PR pile" lines: open PRs, the oldest, and each stuck PR with its reasons."""
    if not states:
        return ["PR pile: no open PRs."]
    oldest = max(states, key=lambda s: s.age)
    stuck = [s for s in states if s.reasons]
    lines = [f"PR pile: {len(states)} open, oldest #{oldest.number} ({hours(oldest.age)}), {len(stuck)} stuck."]
    lines += [f"- #{s.number} {s.title[:80].replace('<!--', '').replace('-->', '')}: {'; '.join(s.reasons)}"
              + (f" (fix: {', '.join(sorted(s.fixes))})" if s.fixes else "") for s in stuck]
    return lines
