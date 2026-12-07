"""Office health check: the thresholds and the workflow lists.

Moved from scripts/office_health.py (#1772), which re-exports the names other code uses."""

from __future__ import annotations

import os
import re
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

BOTS = office_bots.logins()
GATE = "Approval gate"
# The same rule as approval-gate.yml: APPROVE alone or followed by a space, punctuation or a dash.
_APPROVE = re.compile(r"VERDICT: APPROVE([ .,:;!].*|—.*)?")
GREEN = {"SUCCESS", "SKIPPED", "NEUTRAL"}
# How long a PR may sit in each state before it counts as stuck.
NO_VERDICT_AFTER = timedelta(minutes=45)
NO_PUSH_AFTER = timedelta(hours=1)
NOT_MERGED_AFTER = timedelta(minutes=30)

# The safe fixes and the workflow each one starts. Every one is a plain script.
# office-ci.yml starts CI on every open PR head that has none yet (#1555).
FIX_WORKFLOWS = {"gate": "approval-gate.yml", "automerge": "office-automerge.yml", "ci": "office-ci.yml"}
# Per PR: the review desk, for a PR nobody gave a verdict on (it runs the usual reviewers and approver).
REVIEW_WORKFLOW = "office-review-pr.yml"
# The workflows that run Claude: a success of one means the usage limit is not in the way.
CLAUDE_WORKFLOWS = {"Office pipeline", "Office review PR", "Office review", "Office revise", "Office triage",
                    "Office ideas", "Office COO", "Office lessons", "Claude on mention", "PR review"}
REVIEW_RETRY_AFTER =timedelta(hours=2)  # one desk start per PR in this time
# What frees developers the merge-first cap holds back: fix rounds and the conflict fixer.
UNBLOCK_WORKFLOWS = ("office-revise.yml", "office-conflicts.yml")

# Scheduled office workflows: minutes between runs, and whether the office's own token may
# start one (the rest are only flagged, because a start from here would spend Claude usage
# outside their own checks). office-manager.yml runs this check, so it isn't listed.
TIMERS = {
    "office-release.yml": (15, True),
    "office-ci.yml": (30, True),
    "office-automerge.yml": (30, True),
    "office-ideas.yml": (60, True),
    "office-usage-watch.yml": (60, True),
    "office-triage.yml": (180, False),
    "office-coo.yml": (24 * 60, False),
    # Its gate runs daily, off-days too; not startable, since a by-hand run always files (#1131).
    "office-security-audit.yml": (24 * 60, False),
}
LATE_FACTOR = 3
FAILED = ("failure", "timed_out", "startup_failure")
OFFICE_WORKFLOWS = {"Approval gate", "Release", "Publish release", "Merge conflict check"}
FAIL_STREAK = 3
FAIL_RATE = 0.25
FAIL_RATE_MIN_RUNS = 8
OPS_LABEL = "office-ops"
MARKER = "<!-- office-health -->"
_STATE = re.compile(r"<!-- office-health-state (\{.*?\}) -->", re.DOTALL)
TICKET_AFTER = 3  # checks in a row, about 45 minutes
TICKET_PREFIX = "Bug: Office health: "
# office-release.yml starts a due release within 15 minutes, but quiet hours (by default weekdays 9am-5pm Melbourne)
# hold a Monday 10am release until 5pm: 9 hours leaves 2 for the Release run after that (#2298).
RELEASE_OVERDUE_AFTER = timedelta(hours=9)
RELEASE_BRANCH = "release/"
UNUSED_SHARE = 0.25  # under this share of the 5-hour budget used while work waits counts as unused
