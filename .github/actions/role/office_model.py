"""Pick the Claude model and effort for one office role run (#1217).

It lives beside the role action because every job that runs a role has this folder, also the sparse
checkouts, and it comes from the default branch, so a PR can't pick its own model. Standard library only.

Dilshan's rule once the all-Opus window below has ended ("main features and hard stuffs should do opus
and reviews test other stuffs can do sonnet"):
- A run the workflow names a ticket for (spec, design, build, fix rounds), when that ticket or a PR
  for it has the `opus` label: OFFICE_STRONG_MODEL. The `model: fable` trial label (#1512) wins over `opus`
  for those runs and picks FABLE; the approver and reviewers don't use it.
- The code-reviewer, security-reviewer and qa-tester, when the review workflow names the PR as the ticket and the
  PR or a ticket it closes has `opus` (#1935): OFFICE_STRONG_MODEL. A label that can't be read means the usual rule.
- The approver: OFFICE_STRONG_MODEL, which the workflows set per PR (approver-model action).
- First-try fixes a workflow marks light: OFFICE_LIGHT_MODEL.
- Everything else (reviews and tests of PRs without `opus`, fixes, catch-ups, docs): OFFICE_MODEL.
With a variable unset the default is Sonnet, and Opus for OFFICE_STRONG_MODEL.

Prints model=..., effort=... and max_turns=... for GITHUB_OUTPUT, and why on stderr for the job log.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------------------------------
# ALL-OPUS WINDOW. Dilshan's order, 6 Nov: every office role on Opus at max effort until Mon 9 Nov,
# 8:00am Melbourne (AEDT). This is the only place it is set. It ignores the model variables, and after
# the date the rules above come back by themselves. To end it early or extend it, change the date.
# The offset is AEDT (+11), and the log line says AEDT. Melbourne is on AEST (+10) from early April to
# early October, so a date then needs +10 here and AEST in that line.
ALL_OPUS_UNTIL = datetime(2026, 11, 9, 8, 0, tzinfo=timezone(timedelta(hours=11)))
ALL_OPUS_MODEL = "claude-opus-5-5"
ALL_OPUS_EFFORT = "max"
# ---------------------------------------------------------------------------------------------------

OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
FABLE_OVERFLOW = "claude-fable-5-1"  # a constant: never read from a ticket or a variable
FABLE_WORD = "fable"
# The only roles Fable may run for, and only as overflow (#1169). An allowlist, so a new role (an approver, a
# security reviewer, a merge role, anything later) is refused until someone adds it here on purpose.
OVERFLOW_ROLES = frozenset({"backend-developer", "frontend-developer", "ios-developer", "voice-engineer",
                            "ai-engineer", "automation-engineer", "bug-fix-engineer", "integrations-engineer",
                            "ml-engineer"})
OPUS_LABEL = "opus"
# A trial model for one ticket (Dilshan, 11 Nov: compare Fable with Opus on a hard ARVEX ticket). The label wins
# over opus for planning, building and fixing; the approver keeps its own model.
FABLE = "claude-fable-5-2"
FABLE_LABEL = "model: fable"
TRIAL_WHY = f" ({FABLE_LABEL})"  # ends pick_model's reason only when the trial label picked the model
# The roles that run a trial ticket's spec, design, build and fix rounds (office.yml's DEVELOPERS, its designers,
# product-manager and solution-architect). Any other role on that ticket, a reviewer say, keeps its usual model.
TRIAL_ROLES = OVERFLOW_ROLES | {"performance-engineer", "reliability-engineer", "product-manager",
                                "solution-architect", "ui-designer", "conversation-designer"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # what `claude --effort` takes (2.1.310)
MAX_LINKED = 5  # tickets read for one PR
# Higher effort spends more turns on the same work: at max, reviewers with 25 turns ran out (#1429).
TURN_FACTOR = {"xhigh": 2, "max": 3}
# A raised limit stops here: every reviewer (25 to 30) still gets x3, and 90 turns at up to a minute each end
# inside the runners' 2-hour job timeout (scripts/gitea/join-runner.ps1). A workflow's own higher number stays.
TURN_CAP = 90
# A limit under this marks a short job with a small fixed task, so it stays as it is: the outside watch's 15 turns
# must end inside its job's 20 minutes, or the job is cancelled and no digest goes out (office-outside-watch.yml).
TURN_RAISE_FROM = 20

_MODEL = re.compile(r"^[a-z0-9][a-z0-9.-]*(\[1m\])?$")
_LINKED = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|part of)\s+#(\d+)", re.IGNORECASE)
READ_ERRORS = (OSError, ValueError, KeyError, subprocess.SubprocessError)


def all_opus(now: datetime) -> bool:
    return now < ALL_OPUS_UNTIL


def label_names(issue: dict) -> set[str]:
    return {(label.get("name") or "").lower() for label in issue.get("labels") or []}


def linked_tickets(body: str) -> list[int]:
    """The tickets a PR body closes or is part of, first ones first, without repeats."""
    return list(dict.fromkeys(int(n) for n in _LINKED.findall(body or "")))[:MAX_LINKED]


def ticket_labels(number: int, read: Callable[[int], dict], strict: bool = True) -> set[str]:
    """The labels of this ticket, and for a PR also those of the tickets it belongs to. Each one is read once.

    When not strict, a linked ticket that can't be read is skipped with a warning, so the PR's own labels still count.
    """
    issue = read(number)
    labels = label_names(issue)
    if not issue.get("pull_request"):
        return labels
    for n in linked_tickets(issue.get("body") or ""):
        if n == number:
            continue
        try:
            labels |= label_names(read(n))
        except READ_ERRORS as exc:
            if strict:
                raise
            print(f"::warning::Could not read the labels of #{n}, linked from #{number} ({type(exc).__name__}).",
                  file=sys.stderr)
    return labels


def is_opus(number: int, read: Callable[[int], dict]) -> bool:
    """True when this ticket has the label, or it is a PR that has it or belongs to a ticket that does."""
    return OPUS_LABEL in ticket_labels(number, read)


def read_issue(number: int) -> dict:
    done = subprocess.run(["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/{number}"],
                          capture_output=True, text=True, timeout=30, check=True)
    return json.loads(done.stdout)


def pick_effort(env: dict[str, str], now: datetime) -> str:
    """OFFICE_EFFORT if it is valid; otherwise max in the window, and after it the CLI's own default."""
    effort = env.get("OFFICE_EFFORT", "").strip().lower()
    if effort in EFFORTS:
        return effort
    if effort:
        print(f"::warning::OFFICE_EFFORT is not one of {', '.join(EFFORTS)}, so it is ignored.", file=sys.stderr)
    return ALL_OPUS_EFFORT if all_opus(now) else ""


def scale_turns(turns: int, effort: str) -> int:
    """The workflow's turn limit, raised for the effort up to TURN_CAP, and never lowered. A short job's stays."""
    if turns < TURN_RAISE_FROM:
        return turns
    return max(turns, min(turns * TURN_FACTOR.get(effort, 1), TURN_CAP))


def pick_model(role: str, light: bool, ticket: str, env: dict[str, str], now: datetime,
               read: Callable[[int], dict] = read_issue) -> tuple[str, str]:
    """Return (model, why)."""
    if all_opus(now):
        return ALL_OPUS_MODEL, f"the all-Opus window runs until {ALL_OPUS_UNTIL:%a %d %b %H:%M} AEDT"
    strong = env.get("OFFICE_STRONG_MODEL") or OPUS
    if role == "approver":
        return strong, "the approver's model comes from its workflow, Opus if none was picked"
    if ticket.isdigit():
        try:
            labels = ticket_labels(int(ticket), read, strict=False)
        except READ_ERRORS as exc:
            print(f"::warning::Could not read the labels of #{ticket} ({type(exc).__name__}).", file=sys.stderr)
            labels = set()
        if FABLE_LABEL in labels and role in TRIAL_ROLES:
            return FABLE, f"#{ticket} is a Fable trial ticket{TRIAL_WHY}"
        if OPUS_LABEL in labels:
            return strong, f"#{ticket} is an {OPUS_LABEL} ticket"
    if overflow_asked(role, env):
        return FABLE_OVERFLOW, "Fable overflow: an extra developer job while the office is under the week usage line"
    if light and role != "security-reviewer":
        return env.get("OFFICE_LIGHT_MODEL") or SONNET, "light work"
    return env.get("OFFICE_MODEL") or SONNET, "ordinary work"


def overflow_asked(role: str, env: dict[str, str]) -> bool:
    """Fable overflow (#1169): a developer role, the workflow says OVERFLOW=true and the usage watch's mode is boost
    (USAGE_MODE, set from scripts/usage_scope.py by a workflow on the default branch, never from a ticket)."""
    return env.get("OVERFLOW") == "true" and env.get("USAGE_MODE") == "boost" and role in OVERFLOW_ROLES


def fable_refusal(role: str, model: str, env: dict[str, str], trial: bool = False) -> str:
    """Why this role may not run on this model, or "" when it may. Fable is for overflow developer jobs only, so it
    is refused for every other role (approver, security reviewer, merge and any role added later) whichever
    variable or output it came from, and for a developer outside an overflow run. A failed job is better than a
    silent downgrade: the mistake shows. `trial` is True only when the ticket's trial label picked the model, so a
    variable set to the trial model is refused like any other."""
    if FABLE_WORD not in model.lower() or overflow_asked(role, env):
        return ""
    if model == FABLE and trial and role in TRIAL_ROLES:  # the one-ticket trial label (#1512)
        return ""
    return (f"Model '{model}' is Fable, which only runs extra developer jobs in overflow, or the spec, design, build "
            f"and fix jobs of a '{FABLE_LABEL}' ticket. Role '{role}' may not use it here.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opus-ticket", type=int, help="print true or false: is this ticket or PR an opus one")
    args = parser.parse_args()
    if args.opus_ticket is not None:
        try:
            print("true" if is_opus(args.opus_ticket, read_issue) else "false")
        except READ_ERRORS as exc:
            print(f"Could not read #{args.opus_ticket} ({type(exc).__name__}).", file=sys.stderr)
            return 1
        return 0
    env = dict(os.environ)
    now = datetime.now(timezone.utc)
    role = env.get("ROLE", "")
    model, why = pick_model(role, env.get("LIGHT") == "true", env.get("TICKET", "").strip(), env, now)
    if not _MODEL.match(model):
        print(f"::error::Model name '{model}' doesn't look like a Claude model id. "
              "Check OFFICE_MODEL / OFFICE_STRONG_MODEL / OFFICE_LIGHT_MODEL.", file=sys.stderr)
        return 1
    refusal = fable_refusal(role, model, env, trial=why.endswith(TRIAL_WHY))
    if refusal:
        print(f"::error::{refusal}", file=sys.stderr)
        return 1
    turns = env.get("MAX_TURNS", "").strip()
    # 1 or more: a "0" typo must never reach the CLI as --max-turns 0, which may mean a paid run with no turn stop.
    if not turns.isdecimal() or int(turns) < 1:
        # Not echoed: it goes to GITHUB_OUTPUT, where a line break in it could add outputs such as model=.
        print("::error::max_turns must be a whole number of 1 or more.", file=sys.stderr)
        return 1
    effort = pick_effort(env, now)
    print(f"Model pick for {role}: {why}.", file=sys.stderr)
    print(f"model={model}")
    print(f"effort={effort}")
    print(f"max_turns={scale_turns(int(turns), effort)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
