"""Guard (#2322): an approved PR the merge queue set aside for good goes back, instead of holding the digest red.

The merge queue skips a PR at its head with retry "" when nothing but a new push can bring it back (not carryable,
Gitea refused the merge). `pick()` never takes it again at that head, yet it kept `ready-to-merge`, so after an hour the
digest went red on `digest:approved` and stayed red with nobody acting on it (2302 and 2308 on 1 Dec; #2325 only named
the blocker). Now, once such a skip has held for SET_ASIDE at the PR's current head, `ready-to-merge` comes off and the
PR gets one `### delivery-lead` comment with the queue's reason, the same way the conflict guard sends a PR back.

Left alone: skips with retry `ci` or `gate` (the queue brings those back itself), a PR whose head moved, and an
unreadable queue file (no skips). The comment and the label removal are each done once per PR and head, so a round cut
short by the budget finishes the rest next round and nothing repeats. Its Gitea calls are the round's budgeted ones.
"""
from __future__ import annotations

import time

import digest_blockers  # sits next to this file

SET_ASIDE = 30 * 60  # how long a no-retry skip holds at one head before the PR is sent back
READY = "ready-to-merge"


def _labels(p: dict) -> set[str]:
    return {lb["name"] for lb in p.get("labels") or []}


def check(gitea, log, state, prs, now=None, read=digest_blockers.read_queue_skips):
    """Send back each approved PR skipped with no retry at its head for over SET_ASIDE. Returns the PR numbers."""
    now = time.time() if now is None else now
    heads = {str(p["number"]): p["head"]["sha"] for p in prs}
    # seen: PR -> [head, when the skip was first seen there]; told: PR -> head commented on; dropped: PR -> head
    # `ready-to-merge` came off at. A moved head or a closed PR is forgotten.
    for key in ("queue_skip_seen", "queue_skip_told", "queue_skip_dropped"):
        state[key] = {n: v for n, v in (state.get(key) or {}).items()
                      if heads.get(n) == (v[0] if isinstance(v, list) and v else v)}
    seen, told, dropped = state["queue_skip_seen"], state["queue_skip_told"], state["queue_skip_dropped"]
    ready = [p for p in prs if p["base"]["ref"] == "main" and READY in _labels(p)]
    skips = read() if ready else {}
    ids, sent = None, []
    for p in ready:
        n, head = str(p["number"]), p["head"]["sha"]
        s = skips.get(p["number"])
        if not s or s["head"] != head or s["retry"] or n in (state.get("handed") or {}):  # in the helper: not ours
            seen.pop(n, None)  # back in the queue, or skipped with a retry: its half hour starts again next time
            continue
        since = seen.setdefault(n, [head, now])[1]
        if now - since < SET_ASIDE or (told.get(n) == head and dropped.get(n) == head):
            continue  # too soon, or done at this head and a person put the label back: theirs to call
        why = (s["why"] or "no reason left in the queue's log")[:digest_blockers.WHY_MAX]
        if told.get(n) != head:
            gitea("POST", f"/issues/{n}/comments", {"body": (
                f"### delivery-lead\n\nThe merge queue set this PR aside on {head[:7]} ({why}) and won't pick it again "
                f"until the branch changes, so I took `{READY}` off it. A new push from its fixer and a fresh "
                "approval put it back in line.")})
            told[n] = head  # only after the post worked, so a failed comment is retried next round
        if dropped.get(n) != head:
            if ids is None:
                ids = {lb["name"]: lb["id"] for lb in gitea("GET", "/labels?limit=100")}
            gitea("DELETE", f"/issues/{n}/labels/{ids[READY]}")
            dropped[n] = head
        p["labels"] = [lb for lb in p["labels"] if lb["name"] != READY]  # the digest this round sees it gone
        log(f"#{n} set aside by the merge queue at {head[:7]}: {READY} taken off ({why})")
        sent.append(n)
    return sent
