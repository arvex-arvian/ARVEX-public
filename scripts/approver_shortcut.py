"""Find an approver verdict that already covers a commit, so the approver needn't run again.

Reads the PR's issue comments (the JSON pages from `gh api --paginate`, slurped or
not) and the commit about to be reviewed, and prints one JSON line:
{"found": true/false, "approve": true/false, "reason": "...", "carried_from": "<sha>"}.

By default it looks for a verdict on this very commit (#498). With --carry-base it
instead asks whether the latest approval can be carried forward (#501): the PR's
latest verdict is an APPROVE for an older commit, everything since then on the
branch is merges of the base branch, and the PR's own change (its diff from the
merge base) is byte for byte (whitespace included) the one that was approved. Run it inside a full clone
of the PR (fetch-depth 0) so the base branch and both commits are there.

Two more questions keep to one review per commit on our own Gitea (#123):
--any-verdict: does this commit have any approver verdict yet (APPROVE or CHANGES REQUESTED)?
Then the review desk doesn't start again on it. --role <reviewer>: did this reviewer already
review this commit? Then it isn't run again, and its "must_fix" is read from that comment
(any Must fix it names, or a QA "Not ready"), printed as {"found": ..., "must_fix": ...}.

It reads verdicts exactly the way the approval gate does (approval-gate.yml): the
latest `### approver` comment by the office (scripts/office_bots.py) with a "Reviewed: <sha>" line
for this commit, decided by its last "VERDICT:" line. It runs from the default
branch, so a PR can't change how its own verdicts are read. Anything odd means
"found": false, which only ever costs a normal approver run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from approver_model import security_flagged  # noqa: E402  (the same Must fix reading)
from approver_read import (  # noqa: E402, F401  (reading the comments, re-exported)
    approver_verdicts,
    is_approve,
    load_comments,
    reviews,
    role_comments,
)

_SHA = re.compile(r"[0-9a-f]{40}")
_ROLE = re.compile(r"[a-z][a-z-]*")
_NOT_READY = re.compile(r"\bnot ready\b", re.IGNORECASE)


def existing(comments: list[dict], head: str) -> dict:
    """An APPROVE the gate would already read for this commit, if there is one.

    Only an approval is kept. Asking again after CHANGES REQUESTED on the same commit is how
    a verdict gets another look (CI re-run and now green, a blocker that was wrong), so that
    always gets a real run.
    """
    for comment in reversed(approver_verdicts(comments)):
        body = str(comment.get("body", ""))
        if reviews(body, head):
            if is_approve(body):
                return {"found": True, "approve": True,
                        "reason": f"this commit is already approved ({comment.get('created_at', '?')})"}
            return {"found": False, "approve": False,
                    "reason": "this commit's latest verdict is CHANGES REQUESTED, so the approver looks again"}
    return {"found": False, "approve": False, "reason": "no approver verdict on this commit yet"}


def any_verdict(comments: list[dict], head: str) -> dict:
    """Any approver verdict on this very commit: the desk already looked at it, so it doesn't start again."""
    for comment in reversed(approver_verdicts(comments)):
        body = str(comment.get("body", ""))
        if reviews(body, head):
            approve = is_approve(body)
            kind = "APPROVE" if approve else "CHANGES REQUESTED"
            return {"found": True, "approve": approve,
                    "reason": f"this commit already has a verdict ({kind}, {comment.get('created_at', '?')})"}
    return {"found": False, "approve": False, "reason": "no approver verdict on this commit yet"}


def role_review(comments: list[dict], role: str, head: str) -> dict:
    """This reviewer's latest review of this very commit, and whether it asked for a fix.

    A Must fix anywhere in it counts (the same reading as the security check in approver_model.py),
    and so does a QA "Not ready". When in doubt it reads as a Must fix: that costs a fix round, never a
    merge, and the approver still reads every comment.
    """
    for comment in reversed(role_comments(comments, role)):
        body = str(comment.get("body", ""))
        if reviews(body, head):
            must_fix = security_flagged(body) or ("qa-tester" in role and bool(_NOT_READY.search(body)))
            return {"found": True, "must_fix": must_fix,
                    "reason": f"the {role} already reviewed this commit ({comment.get('created_at', '?')})"}
    return {"found": False, "must_fix": True, "reason": f"the {role} has not reviewed this commit yet"}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def is_ancestor(older: str, newer: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], capture_output=True).returncode == 0


def own_change(base: str, commit: str) -> str:
    """The patch id of the PR's own change at this commit: its diff from the merge base."""
    merge_base = git("merge-base", base, commit).strip()
    # No external diff or textconv drivers: the checkout may hold the PR's own .gitattributes.
    diff = git("diff", "--no-ext-diff", "--no-textconv", "--binary", merge_base, commit)
    if not diff:
        return ""
    # --verbatim: plain patch ids ignore whitespace, and a re-indent changes what Python and YAML do.
    ids = subprocess.run(["git", "patch-id", "--verbatim"], input=diff, capture_output=True, text=True, check=True)
    return ids.stdout.split(" ", 1)[0].strip()


def only_base_merged(approved: str, head: str, base: str) -> bool:
    """Every commit on the branch since the approval is a merge that brings in the base branch."""
    commits = git("rev-list", "--first-parent", "--parents", f"{approved}..{head}").split("\n")
    commits = [c.split() for c in commits if c.strip()]
    if not commits:
        return False
    for _sha, *parents in commits:
        if len(parents) < 2 or not all(is_ancestor(p, base) for p in parents[1:]):
            return False
    return True


def carry_forward(comments: list[dict], head: str, base: str) -> dict:
    """An earlier APPROVE that still holds because only the base branch was merged in since."""
    no = {"found": False, "approve": False}
    verdicts = approver_verdicts(comments)
    if not verdicts:
        return {**no, "reason": "no earlier approver verdict"}
    latest = str(verdicts[-1].get("body", ""))
    approved = next((m.group(1) for m in re.finditer(r"^Reviewed: ([0-9a-f]{40})\s*$", latest, re.M)), "")
    if not approved or not is_approve(latest):
        return {**no, "reason": "the latest approver verdict is not an APPROVE"}
    if approved == head:
        return {**no, "reason": "the latest approval is for this commit"}
    if not is_ancestor(approved, head):
        return {**no, "reason": f"the approved commit {approved[:7]} is not part of this branch any more"}
    if not only_base_merged(approved, head, base):
        return {**no, "reason": f"commits other than merges of {base} came after the approval"}
    before, after = own_change(base, approved), own_change(base, head)
    if not before or before != after:
        return {**no, "reason": "the PR's own change differs from the approved one"}
    reason = f"only {base} was merged in since the approval of {approved[:7]}, and the PR's own change is identical"
    return {"found": True, "approve": True, "carried_from": approved, "base": base, "reason": reason}


def carried_comment(head: str, result: dict, ci: str) -> str:
    """The approver comment that keeps a carried approval, in the format the gate reads."""
    approved = result["carried_from"]
    base = result.get("base", "main").removeprefix("origin/")
    return (f"### approver\nReviewed: {head}\n\n"
            f"No Claude run: {result['reason']} (same patch id), so the approval of {approved} still holds. {ci}\n\n"
            f"VERDICT: APPROVE. Carried forward from {approved[:7]}: only {base} was merged in.\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--head", required=True, help="the commit about to be reviewed")
    parser.add_argument("--comments", required=True, help="file with the PR's issue comments (JSON)")
    parser.add_argument("--carry-base", help="base branch ref (origin/main): check for an approval to carry forward")
    parser.add_argument("--comment-file", help="with --carry-base: write the approver comment here when it carries")
    parser.add_argument("--ci", default="", help="with --comment-file: a line on CI's result for the comment")
    parser.add_argument("--any-verdict", action="store_true",
                        help="found when this commit has any approver verdict, APPROVE or CHANGES REQUESTED")
    parser.add_argument("--role", help="a reviewer role: found when it already reviewed this commit")
    args = parser.parse_args()
    try:
        if not _SHA.fullmatch(args.head):
            raise ValueError("not a full commit sha")
        if args.role is not None and not _ROLE.fullmatch(args.role):
            raise ValueError("not a role name")
        with open(args.comments, encoding="utf-8") as f:
            comments = load_comments(f.read())
        if args.role:
            result = role_review(comments, args.role, args.head)
        elif args.any_verdict:
            result = any_verdict(comments, args.head)
        elif args.carry_base:
            result = carry_forward(comments, args.head, args.carry_base)
            if result["found"] and args.comment_file:
                with open(args.comment_file, "w", encoding="utf-8") as f:
                    f.write(carried_comment(args.head, result, args.ci))
        else:
            result = existing(comments, args.head)
    except Exception as exc:  # noqa: BLE001 - anything odd means a normal approver run
        result = {"found": False, "approve": False, "must_fix": True,
                  "reason": f"could not read the verdicts ({type(exc).__name__})"}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
