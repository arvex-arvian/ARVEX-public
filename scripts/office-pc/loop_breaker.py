"""Loop breaker (#1989): do the two fixes the developer sandbox can't, so revise rounds stop going round empty.

On 23 Nov six PRs went round for hours: the approver asked for a merge of main or a PR body edit (`Closes #N` ->
`Part of #N`), and the developer sandbox is denied `git merge` and `gh pr edit`, so every revise round pushed
nothing. This runs from the Delivery Lead every 10 minutes (plain script, no Claude). For each open PR whose latest
approver verdict by the office bot is CHANGES REQUESTED, at most once per approver comment:

- the verdict asks to merge main (or CI fails only from being behind) and git can merge alone -> merge main into the
  `office/*` branch in the Delivery Lead's clone and push; a real conflict is left to the conflict fixer;
- the verdict asks to change `Closes #N` to `Part of #N` -> edit the PR body through the API.

A new commit starts CI and a review on its own; otherwise a body edit, or a branch that already had main, dispatches
the review desk. Anything else in the verdict stays with the developer. Nothing is force-pushed and nothing is closed.
Git goes through the Delivery Lead's `git` (token in the environment, a timeout on every call, #1572, #1653). A failed
fetch, merge or push is tried again next round, up to MAX_TRIES, and no merge starts once the round budget is used.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

# Only our own Gitea is read, where these names can't be registered by anyone else: a verdict from anyone else
# (or Dilshan quoting one) must not push a merge, edit a body or start a paid review.
AUTHORS = office_bots.GITEA_BOTS
DONE_KEY = "loop_breaker_done"  # approver comment ids already handled
TRIES_KEY = "loop_breaker_tries"  # approver comment id -> failed merge attempts so far
MAX_TRIES = 3
IDENTITY = ("-c", "user.name=arvex-bot", "-c", "user.email=arvex-bot@localhost")
PART_OF = re.compile(r"`?Closes #(\d+)`?\s*(?:to|->|→)\s*`?Part of #\1`?", re.I)
MERGE_MAIN = re.compile(r"merge `?(?:origin/)?main`? into|merge (?:the )?main|Update branch|is behind main", re.I)


class OutOfTime(Exception):
    """The round budget ended before the push: not a failed try, the next round starts again."""


def _run(git, *args: str, cwd: str | None = None) -> str:
    rc, out = git(*args, cwd=cwd) if cwd else git(*args)
    if rc:
        step = next(a for a in args if not a.startswith("-") and "=" not in a)
        raise RuntimeError(f"git {step}: {out[-200:]}")
    return out


def merge_main(git, branch: str, out_of_time=lambda: False) -> str | None:
    """Merge origin/main into `branch` and push. The new head, "" when the branch already has main, None when git
    can't merge alone. RuntimeError when git fails or times out; OutOfTime when the budget ends before the push."""
    _run(git, "fetch", "-q", "origin")
    rc, out = git("merge-tree", "--write-tree", "origin/main", f"origin/{branch}")
    if rc == 1:
        return None  # a real conflict: the conflict fixer's job
    if rc:
        raise RuntimeError(f"git merge-tree: {out[-200:]}")
    rc, out = git("merge-base", "--is-ancestor", "origin/main", f"origin/{branch}")
    if rc == 0:
        return ""
    if rc != 1:
        raise RuntimeError(f"git merge-base: {out[-200:]}")
    wt = tempfile.mkdtemp(prefix="dl-loopfix-")
    try:  # a git call that times out must not leave the worktree behind
        _run(git, "worktree", "add", "-q", "--detach", wt, f"origin/{branch}")
        _run(git, *IDENTITY, "merge", "-q", "--no-edit", "-m", f"Merge main into {branch}", "origin/main", cwd=wt)
        if out_of_time():  # the push is the slow network call: it waits for the next round
            raise OutOfTime
        head = _run(git, "rev-parse", "HEAD", cwd=wt)
        _run(git, "push", "-q", "origin", f"{head}:refs/heads/{branch}", cwd=wt)
        return head
    finally:
        try:  # a cleanup that times out must not hide the merge or push error being raised
            git("worktree", "remove", "--force", wt)
        except (RuntimeError, OSError):
            pass
        shutil.rmtree(wt, ignore_errors=True)  # `worktree add` failed: the mkdtemp folder was never registered


def part_of(body: str, issue: str) -> str:
    """`body` with every closing keyword for #issue (Closes, Fixes, Resolves, any case) turned into Part of."""
    return re.sub(rf"\b(?:closes|fixes|resolves) #{issue}\b", f"Part of #{issue}", body, flags=re.I)


def check(call, git, log, state: dict, out_of_time=lambda: False) -> list[str]:
    done = set(state.get(DONE_KEY, []))
    tries: dict[str, int] = state.setdefault(TRIES_KEY, {})
    did: list[str] = []

    def finish(cid: int) -> None:
        done.add(cid)
        tries.pop(str(cid), None)
        state[DONE_KEY] = sorted(done)[-300:]  # saved per PR, so a budget stop on a later PR can't repeat it

    for pr in call("GET", "/pulls?state=open&limit=50"):
        n = pr["number"]
        if "changes-requested" not in {lb["name"] for lb in pr["labels"]}:
            continue
        verdicts = [c for c in call("GET", f"/issues/{n}/comments")
                    if (c.get("user") or {}).get("login") in AUTHORS and c["body"].startswith("### approver")]
        if not verdicts or verdicts[-1]["id"] in done or "CHANGES REQUESTED" not in verdicts[-1]["body"]:
            continue
        cid, text = verdicts[-1]["id"], verdicts[-1]["body"]
        merged: str | None = ""
        asked_merge = bool(MERGE_MAIN.search(text)) and pr["head"]["ref"].startswith("office/")
        if asked_merge:
            try:
                if out_of_time():
                    raise OutOfTime
                merged = merge_main(git, pr["head"]["ref"], out_of_time)
            except OutOfTime:
                log("loop breaker: merge skipped: round budget")
                break
            except (RuntimeError, OSError) as err:
                tries[str(cid)] = tries.get(str(cid), 0) + 1
                if tries[str(cid)] < MAX_TRIES:
                    log(f"loop breaker: #{n} merge failed, next round tries again: {err}")
                    continue  # nothing else either, so the body edit and the review wait for the merge
                log(f"loop breaker: #{n} merge failed {MAX_TRIES} times, left to the developer: {err}")
                asked_merge = False  # nothing new for a review to see
            else:
                did.append(f"#{n}: merged main ({merged[:8]})" if merged else
                           f"#{n}: main needs the conflict fixer" if merged is None else f"#{n}: already has main")
        body_fixed = False
        for issue in sorted(set(PART_OF.findall(text))):
            new = part_of(pr["body"] or "", issue)
            if new != (pr["body"] or ""):
                call("PATCH", f"/pulls/{n}", {"body": new})
                pr["body"], body_fixed = new, True
                did.append(f"#{n}: body Closes #{issue} -> Part of #{issue}")
        # a pushed merge starts CI and the review by itself, and so will the conflict fixer's push
        if merged == "" and (body_fixed or asked_merge):
            call("POST", "/actions/workflows/office-review-pr.yml/dispatches",
                 {"ref": "main", "inputs": {"pr_number": str(n)}})
        finish(cid)
    for line in did:
        log(f"loop breaker: {line}")
    return did
