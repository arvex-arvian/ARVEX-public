"""Triage actions for the delivery lead, with its limits enforced here rather than in a prompt.

The delivery lead reads tickets anyone can file (the repo is public), so it gets this
script instead of raw `gh issue edit/close/comment`. Run by .github/workflows/office-triage.yml.
Build roles read ticket comments as part of the spec, so the model never writes comment text:
it picks a fixed sentence. Only closing comments may add issue numbers, since the ticket is then closed.

    python scripts/triage_action.py label N add "priority: high"
    python scripts/triage_action.py label N remove needs-info
    python scripts/triage_action.py close N duplicate 12
    python scripts/triage_action.py close N not-planned small-gain
    python scripts/triage_action.py comment N stuck
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office and its owner are, on GitHub and on Gitea)

try:
    from scripts.office_manager import _CLOSES, OFFICE_OPS, QUEUE
except ImportError:  # run as `python scripts/triage_action.py`
    from office_manager import _CLOSES, OFFICE_OPS, QUEUE

LABELS = ("priority: high", "needs-info", "blocked")
COMMENTS = {
    "stuck": "In progress for over a day with no open pull request. It may need a free slot or a fresh start.",
    "no-activity": "No activity for 7 days. Close it if it is no longer wanted.",
    "needs-info": "Details are missing; the office will fill them.",
    "blocked": "This waits on something outside the office: an account, a device or a decision elsewhere.",
}
NOT_PLANNED = {
    "small-gain": "the gain is small for the work it needs",
    "risky": "the risk is high for the benefit",
    "breaks-rule": "it breaks a project rule in CLAUDE.md",
    "done": "it is already done",
    "superseded": "another ticket replaces it",
}
SIGN_OFF = "(Delivery lead. Reopen it if this is wrong.)"
MAX_CLOSES = 10
COUNTER = Path(".office/closes")


def refusal(action: str, issue: dict, owner: str, has_open_pr: bool, closes_so_far: int, label: str = "") -> str:
    """Why this action is not allowed, or "" if it is."""
    title = issue.get("title", "")
    author = (issue.get("author") or {}).get("login", "")
    labels = {lab["name"] for lab in issue.get("labels", [])}
    if issue.get("state", "OPEN") != "OPEN":
        return "the issue is not open"
    if re.match(r"(?i)epic\b", title) or title.startswith("Proposal:"):
        return "epics and proposals are left alone"
    if OFFICE_OPS in labels:
        return "office-ops issues are left alone"
    if has_open_pr:
        return "a pull request is open for it"
    if QUEUE in labels:
        return "Dilshan queued it (office-queue)"
    if action == "comment":
        return ""  # fixed sentences only, so fine on Dilshan's tickets
    if author == owner:
        return "the ticket was written by Dilshan (comment instead)"
    if action == "label" and label not in LABELS:
        return f"only these labels: {', '.join(LABELS)}"
    if action == "close" and closes_so_far >= MAX_CLOSES:
        return f"already closed {MAX_CLOSES} tickets this run"
    return ""


def refs(numbers: list[int]) -> str:
    return f" See {', '.join(f'#{n}' for n in numbers)}." if numbers else ""


def close_comment(kind: str, why: str, numbers: list[int]) -> str:
    """The closing comment, built from fixed parts. Raises ValueError for anything else."""
    if kind == "duplicate":
        if len(numbers) != 1 or why:
            raise ValueError("close N duplicate <kept issue number>")
        return f"Duplicate of #{numbers[0]}. {SIGN_OFF}"
    if kind == "not-planned" and why in NOT_PLANNED:
        return f"Closed as not planned: {NOT_PLANNED[why]}.{refs(numbers)} {SIGN_OFF}"
    raise ValueError(f"close N not-planned <{'|'.join(NOT_PLANNED)}> [issue numbers]")


def issue_number(text: str) -> int:
    return int(text.lstrip("#"))


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def open_pr_for(repo: str, number: int) -> bool:
    prs = json.loads(gh("pr", "list", "-R", repo, "--state", "open", "--limit", "200", "--json", "body") or "[]")
    return any(number in {int(n) for n in _CLOSES.findall(pr.get("body") or "")} for pr in prs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("label")
    p.add_argument("number", type=int)
    p.add_argument("change", choices=("add", "remove"))
    p.add_argument("label")
    p = sub.add_parser("close", help="close N duplicate <kept> | close N not-planned <why> [#ref ...]")
    p.add_argument("number", type=int)
    p.add_argument("kind", choices=("duplicate", "not-planned"))
    p.add_argument("rest", nargs="+", help=f"the kept issue number, or one of: {', '.join(NOT_PLANNED)}")
    p = sub.add_parser("comment")
    p.add_argument("number", type=int)
    p.add_argument("kind", choices=tuple(COMMENTS))
    args = parser.parse_args()

    text = ""
    try:
        if args.action == "close":
            why = "" if args.kind == "duplicate" else args.rest[0]
            text = close_comment(args.kind, why, [issue_number(r) for r in args.rest[1 if why else 0:]])
        elif args.action == "comment":
            text = COMMENTS[args.kind]
    except ValueError as err:
        parser.error(str(err))

    repo = os.environ["GITHUB_REPOSITORY"]
    owner = office_bots.owner(repo)
    issue = json.loads(gh("issue", "view", str(args.number), "-R", repo, "--json", "title,author,labels,state"))
    closes = int(COUNTER.read_text()) if COUNTER.exists() else 0
    why = refusal(args.action, issue, owner, open_pr_for(repo, args.number), closes, label=getattr(args, "label", ""))
    if why:
        print(f"Refused: #{args.number}: {why}.", file=sys.stderr)
        return 1
    n = str(args.number)
    if args.action == "label":
        gh("issue", "edit", n, "-R", repo, f"--{args.change}-label", args.label)
    elif args.action == "close":
        gh("issue", "close", n, "-R", repo, "--reason", "not planned", "--comment", text)
        COUNTER.parent.mkdir(exist_ok=True)
        COUNTER.write_text(str(closes + 1))
    else:
        gh("issue", "comment", n, "-R", repo, "--body", text)
    print(f"Done: {args.action} #{n}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
