"""The extra data for ARVEX HQ's CARDS and INBOX tabs (#1183, #1185), written next to the office's data.json.

A plain script: no Claude calls. The hourly refresh on the PC runs it after `office_dashboard.py`:

    python scripts/hq_data.py --out C:\\gitea\\www\\office\\hq-extra.json

- INBOX: the open Gitea issues labelled `waiting-on-dilshan` (and `discuss-later`), from the same environment
  `office_dashboard.py` uses (GITEA_URL, GITEA_TOKEN, GITHUB_REPOSITORY). An issue whose body starts with
  `inbox: <GROUP>` goes in that group; the rest go under DECIDE. Only the number, title and group are written:
  the page builds each link from data.json's own `web` and `repo`.
- ANSWERED (#1484): a `waiting-on-dilshan` ticket whose newest comment is Dilshan's (his login is OFFICE_OWNER, so
  set it in the refresh's environment too) or an office comment quoting him on a `Dilshan: "` line leaves the inbox
  and goes to `answered_waiting` (number, title, answered_at): his answer hasn't reached the owning thread. Read
  only: one comments read per waiting ticket; no comment or label is ever written.
- CARDS: EARNINGS, VIDEOS, CALENDAR, REPORTS and ACCOUNTS from files in the repo (and, with --shorts-dir, the
  local Shorts upload log). Never money figures, logins or other private values.
- USAGE (#1168): the latest reading of each weekly pool (all models, Fable) from the usage watch's state comment on
  the Office ops issue and from `dilshans-requests/usage/readings.json` (rows added by hand from Dilshan's /usage
  screenshots). A pool with no usable reading is null; the page says "no reading yet".

When Gitea can't be reached, the last good inbox and its time (`inbox_last_ok`) are kept and `inbox_error` says why;
the page shows them as "last seen X ago". Only when there has never been a real inbox is `inbox` null (example
items). The cards are still written.

The code lives in hq_data_inbox.py, hq_data_cards.py, hq_data_usage.py and hq_data_gitea.py (#1772). This file keeps
main() and the reads built on patched names, and re-exports every name that moved, so old imports and patches work.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage_plan  # noqa: E402, F401  (the week plan's line and rules)
import usage_watch  # noqa: E402  (the usage watch's reading rules and state comment)
from hq_data_cards import (  # noqa: E402, F401  (re-exported: the CARDS and build() moved there in #1772)
    _REPORT,
    EARNING_DOCS,
    LIVE_TABLE_DOC,
    PLATFORMS,
    PROPOSAL_DOC,
    REPORTS_DIR,
    SCHEDULE,
    _slot_at,
    _table_rows,
    accounts,
    build,
    calendar,
    earnings,
    next_post,
    public_videos,
    reports,
    uploads,
    videos,
)
from hq_data_gitea import gitea_comments, gitea_issues, gitea_last_runs  # noqa: E402  (moved there in #1772)
from hq_data_inbox import (  # noqa: E402, F401  (re-exported: the pure INBOX code moved there in #1772)
    _GROUP_WORDS,
    _INBOX_LINE,
    ANSWER_PREFIX,
    GROUPS,
    INBOX_LABEL,
    LATER,
    LATER_LABEL,
    _labels,
    answered_at,
    inbox_group,
    inbox_items,
    last_good_inbox,
    split_answered,
)
from hq_data_usage import (  # noqa: E402, F401  (re-exported: the USAGE tab moved there in #1772)
    DAY_JOB_PCT,
    DAYS,
    MELBOURNE,
    OFFICE_PER_DAY,
    POOLS,
    USAGE_LINE,
    USAGE_READINGS,
    _read,
    _stamp,
    plan_rules_view,
    pool_reading,
    screenshot_readings,
    usage,
    usage_day,
    watch_candidates,
)
from office_bots import commenters, owner  # noqa: E402  (Dilshan's login: OFFICE_OWNER, else the repo owner)
from office_health import TIMER_GROUPS, off_workflows  # noqa: E402, F401  (the same timer check the health run makes)

ROOT = Path(__file__).resolve().parent.parent

# All comment reads of one run share this budget (each read at most 60 s), so 10x waiting tickets on a slow Gitea
# still end well inside the 10-minute refresh. A ticket not read in time stays in the inbox (#1484).
# The urlopen timeout bounds each socket wait, not a whole read, so a Gitea trickling one body can overrun the
# budget by that read; the run still stops reading once the budget is spent.
COMMENTS_BUDGET_S = 120.0


# ---- INBOX (Gitea reads) -------------------------------------------------------------------------------------
def gitea_inbox(clock: Callable[[], float] = monotonic) -> tuple[list[dict], list[dict]]:
    """(inbox, answered_waiting) from Gitea. A failed issues read raises, so the caller keeps the last good pair.
    A failed comments read only keeps that one ticket in the inbox (not answered), and so does every ticket left
    unread once COMMENTS_BUDGET_S is spent."""
    items = inbox_items(gitea_issues(INBOX_LABEL), gitea_issues(LATER_LABEL))
    comments: dict[int, list[dict]] = {}
    deadline, skipped = clock() + COMMENTS_BUDGET_S, 0
    for item in items:
        if item["group"] == LATER:
            continue
        left = deadline - clock()
        if left <= 0:
            skipped += 1
            continue
        try:
            comments[item["number"]] = gitea_comments(item["number"], timeout=min(60.0, left))
        except (OSError, ValueError, http.client.HTTPException) as exc:  # e.g. IncompleteRead: a dropped body
            print(f"hq_data: comments of #{item['number']} not read ({type(exc).__name__}); kept in the inbox")
    if skipped:
        print(f"hq_data: comments budget ({COMMENTS_BUDGET_S:.0f} s) spent, {skipped} tickets kept in the inbox")
    return split_answered(items, comments, owner(os.environ.get("GITHUB_REPOSITORY", "")), commenters())


def gitea_usage_state() -> dict | None:
    """The usage watch's state comment from the open Office ops issue on Gitea, or None when it isn't there."""
    base, repo = os.environ["GITEA_URL"].rstrip("/"), os.environ["GITHUB_REPOSITORY"]
    headers = {"Authorization": f"token {os.environ['GITEA_TOKEN']}"}
    for issue in gitea_issues(usage_watch.OPS_LABEL):
        mine: list[dict] = []
        for page in range(1, 21):
            req = urllib.request.Request(
                f"{base}/api/v1/repos/{repo}/issues/{int(issue['number'])}/comments?limit=50&page={page}",
                headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                comments = json.loads(resp.read().decode("utf-8"))
            # only the office's own accounts count: a marker comment from anyone else is not the watch
            mine += [c for c in comments if isinstance(c, dict)
                     and str(c.get("body") or "").startswith(usage_watch.MARKER)
                     and (c.get("user") or {}).get("login") in usage_watch.BOTS]
            if len(comments) < 50:
                break
        if mine:
            return usage_watch.state_of(mine[-1]["body"])
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--out", default="site/hq-extra.json")
    parser.add_argument("--root", default=str(ROOT), help="the repo checkout to read the docs and reports from")
    parser.add_argument("--shorts-dir", help="the local data/youtube/shorts folder (upload log); none = not connected")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    out = Path(args.out)
    inbox, error, inbox_ok, answered = None, None, now.isoformat(timespec="seconds"), []
    try:
        inbox, answered = gitea_inbox()
    except (KeyError, OSError, ValueError) as exc:
        error = type(exc).__name__
        kept = last_good_inbox(out)  # keep what Dilshan last saw; the page shows examples only if there never was one
        inbox, inbox_ok, answered = kept if kept else (None, None, [])
    off = None  # unknown (Gitea unreachable) is not "off": the page then shows no tag
    try:
        off = off_workflows(gitea_last_runs(), now)
    except (KeyError, OSError, ValueError, AttributeError):
        pass
    watch = None  # unknown (Gitea unreachable): the screenshot readings stay, and the page never invents a figure
    try:
        watch = gitea_usage_state()
    except (KeyError, OSError, ValueError, AttributeError, TypeError):
        pass
    shorts = Path(args.shorts_dir) if args.shorts_dir else None
    data = build(now=now, root=Path(args.root), inbox=inbox, shorts_dir=shorts, inbox_error=error, off=off,
                 inbox_last_ok=inbox_ok, answered=answered, watch_state=watch,
                 public=public_videos(out.with_name("youtube-public.json")),
                 pacer_step=out.with_name("usage-pacer.json"))  # the Delivery Lead's ladder step (#2289)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)
    print(f"Wrote {out}: {'no' if inbox is None else len(inbox)} inbox items, {len(answered)} answered"
          f"{' (' + error + ')' if error else ''}, {data['cards']['reports']['count']} reports, "
          f"{data['cards']['accounts']['count']} platforms")


if __name__ == "__main__":
    main()
