"""Test checklist (#2279): what a tick and a comment do.

- A newly ticked box closes its feature's open tickets with one "tested by Dilshan" comment. Each is done once (the
  key goes in `final`); a failed call leaves the key out, so the next round tries again.
- Each new comment by the owner on the checklist that isn't `confirmed` becomes one `bug` ticket linking back. Its
  id goes in `seen`, so it is never filed twice. Comments by anyone else (the office's bots) are never read as his.
"""
from __future__ import annotations

import re

import test_checklist_build as build

MAX_BUGS = 5  # a round files at most this many: the rest wait for the next round
CONFIRMED = re.compile(r"(?i)^\W*confirm(?:ed)?\W*$")


def close_tested(call, log, feat_key: str, checklist: int) -> None:
    """Comments on and closes every open ticket of the feature. A `Part of`-only ticket (p:#N) gets the comment but
    stays open: its PR said work is left (lesson 9). A failed call raises, so the key isn't final yet."""
    feat = build.Feature(feat_key)
    for n in feat.tickets:
        issue = call("GET", f"/issues/{n}") or {}
        if issue.get("state") != "open":
            continue
        if not feat.closes:
            call("POST", f"/issues/{n}/comments", {"body": f"Tested by Dilshan (test checklist #{checklist}): the "
                                                             "merged part works. Left open: its PR said work is left."})
            log(f"test checklist: #{n} part tested by Dilshan, left open")
            continue
        if any(lb.get("name") == "epic" for lb in issue.get("labels") or []):
            log(f"test checklist: #{n} is an epic, left open")
            continue
        call("POST", f"/issues/{n}/comments", {"body": f"Tested by Dilshan (test checklist #{checklist}): final, "
                                                         "no more polishing. A bug he finds gets a new ticket."})
        call("PATCH", f"/issues/{n}", {"state": "closed"})
        log(f"test checklist: #{n} tested by Dilshan, closed")


def ticks(call, log, st: dict, body: str) -> dict[str, bool]:
    """Acts on every box ticked since the last round. The parsed boxes, for the counts. Only the lines this script
    published (`keys` in the state) count: a line someone added to the issue later closes nothing."""
    boxes = build.parse(body)
    keys = st.setdefault("keys", list(boxes))  # a state from before keys were kept: the body as it is now
    boxes = {k: v for k, v in boxes.items() if k in keys}
    final = st.setdefault("final", [])
    for key, ticked in boxes.items():
        if not ticked or key in final:
            continue
        try:
            close_tested(call, log, key, st["open"])
            final.append(key)
        except Exception as err:  # noqa: BLE001 - one feature's failure leaves the others, retried next round
            log(f"test checklist: closing {key} failed ({type(err).__name__}), next round tries again")
    return boxes


def file_bug(call, log, comment: dict, checklist: int, bug_label: int | None) -> int:
    text = (comment.get("body") or "").strip()
    first = build.clean(text, 60)
    body = (f"Dilshan found this while testing (test checklist #{checklist}, comment {comment['id']}):\n\n" +
            "\n".join("> " + row for row in text.splitlines()) +
            f"\n\nDone when: the fault he describes is gone and he confirms it.\n\nFrom #{checklist} (#2279).")
    issue = call("POST", "/issues", {"title": f"Bug: from test checklist #{checklist}: {first}", "body": body,
                                     "labels": [bug_label] if bug_label else []})
    log(f"test checklist: comment {comment['id']} filed as bug #{issue['number']}")
    return issue["number"]


def comments(call, log, st: dict, owner: str, bug_label: int | None) -> bool:
    """Files the owner's new comments as bugs. True when he has commented `confirmed` (now or earlier)."""
    seen = st.setdefault("seen", [])
    filed = 0
    for c in call("GET", f"/issues/{st['open']}/comments") or []:
        if c["id"] in seen or ((c.get("user") or {}).get("login") or "").lower() != owner.lower():
            continue
        if CONFIRMED.match(c.get("body") or ""):
            st["confirmed"] = True
        elif filed >= MAX_BUGS:
            continue
        else:
            file_bug(call, log, c, st["open"], bug_label)
            filed += 1
        seen.append(c["id"])
    return bool(st.get("confirmed"))
