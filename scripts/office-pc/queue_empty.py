"""An empty queue is a question for Dilshan, not a red (#1763).

"Nothing queued can start" (digest key `dry`) turned the health page red and filed a "Red guard" ticket, and came back
after #1517 was closed. #1517 fixed tickets that looked queued but could never start (no milestone, key `never`); it
didn't cover the other way the queue runs dry: every ticket left in the milestones the office may queue on its own
(OFFICE_BOT_QUEUE_MILESTONES) is held (needs a person, waiting on Dilshan, office-may-not-change ...), so the hourly
queue top-up (scripts/office_queue_topup.py, run by the office alarm) has nothing safe to add. No fix in the office can
clear that: only Dilshan can pick more work.

So when the top-up's own state says the queue is dry and it ran in the last TOPUP_FRESH seconds, `reshape` turns the
digest's `dry` into `empty`: not red on the health page, pushed once a day, and `ask` files ONE ticket labelled
waiting-on-dilshan (it shows in HQ's inbox) instead of a Red guard ticket. While the top-up hasn't run or can't be read,
`dry` stays a red, as before. The ask is filed again only after the queue was full again in between.
"""
from __future__ import annotations

import json
import os
import pathlib
import time
from datetime import datetime

TOPUP_FRESH = 2 * 3600  # the top-up runs hourly: older than this, its word on the queue doesn't count
# Where the office alarm keeps the top-up's state on DILSHAN: ARVEX_TOPUP_STATE, else the first that exists.
CANDIDATES = (pathlib.Path(r"C:\gitea\dashboard\repo\data\office_topup.json"),
              pathlib.Path(r"C:\Users\dilsh\ARVEX\data\office_topup.json"))
ASK_TITLE = "Queue empty: choose what the office builds next"
ASK_LABEL = "waiting-on-dilshan"
EMPTY = ("The office queue is empty: every ticket left in the milestones the office may queue by itself is held "
         "(needs a person, waits on you, or may not be changed by the office). Queue tickets yourself, or add a "
         "milestone to OFFICE_BOT_QUEUE_MILESTONES.")


def topup_state(paths=None) -> dict | None:
    env = os.environ.get("ARVEX_TOPUP_STATE", "").strip()
    for path in paths or ([pathlib.Path(env)] if env else CANDIDATES):
        try:
            return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def topup_says_empty(st: dict | None, now: float) -> bool:
    """The top-up's last finished run found the queue dry with nothing safe to add, recently.

    `last_run` is written as a run starts, so it alone doesn't say the run found anything: the queue_dry problem is
    kept only while each finished run finds it dry, and a run that couldn't read Gitea (`unreadable_runs` above 0)
    proves nothing. A run that started and died leaves the previous run's answer, at most an hour older."""
    if not isinstance(st, dict) or "queue_dry" not in (st.get("problems") or {}) or st.get("unreadable_runs"):
        return False
    try:
        last = datetime.fromisoformat(str(st.get("last_run")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return 0 <= now - last <= TOPUP_FRESH


def reshape(queue: dict[str, str], now: float, st: dict | None = None) -> dict[str, str]:
    """The digest's queue problems, with `dry` turned into `empty` when the top-up confirms there is nothing to add."""
    if "dry" not in queue or not topup_says_empty(topup_state() if st is None else st, now):
        return dict(queue)
    out = {k: v for k, v in queue.items() if k != "dry"}
    out["empty"] = EMPTY
    return out


def ask(call, log, state: dict, now: float | None = None) -> int | None:
    """One waiting-on-dilshan ticket while the queue is empty. Its number when one is filed now, else None."""
    now = time.time() if now is None else now
    st = state.setdefault("queue_empty", {})
    empty = "empty" in ((state.get("digest") or {}).get("found") or {})
    if not empty:
        st.pop("asked", None)  # the queue filled up: a later empty queue gets a new ask
        return None
    if st.get("asked"):
        return None
    import bug_milestone
    import red_tickets  # here: red_tickets imports this module when it files tickets

    labels = red_tickets.all_labels(call)  # #2139: the one paged label read, shared with the red tickets
    same = [i for i in call("GET", f"/issues?state=open&type=issues&labels={ASK_LABEL}&limit=50")
            if i["title"] == ASK_TITLE]
    if same:
        st["asked"] = same[0]["number"]
        return None
    body = (f"{EMPTY}\n\nNothing is broken: the hourly queue top-up found no ticket it may add safely. The health page "
            "shows this as waiting, not red (#1763). Close this once the office has work again.")
    if ASK_LABEL not in labels:  # #2139: filed anyway, but it won't show in HQ's inbox until the label is added
        log(f"WARNING queue empty: no {ASK_LABEL} label in Gitea, so the ask has no label; HQ's inbox won't show it")
    issue = call("POST", "/issues", {"title": ASK_TITLE, "body": body,
                                     "labels": [labels[ASK_LABEL]] if ASK_LABEL in labels else [],
                                     **bug_milestone.milestone_field(call, log, "queue empty")})  # #2275
    st["asked"] = issue["number"]
    log(f"queue empty: asked Dilshan in #{issue['number']}")
    return issue["number"]
