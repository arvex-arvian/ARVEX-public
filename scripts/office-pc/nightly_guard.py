"""The nightly full test run becomes a ticket when it fails (1 Dec, #2290: pull requests no longer run the tests).

Run by the Delivery Lead every round. Looks at the newest finished scheduled ci.yml run on main (12:30am and 12:30pm
Melbourne since #2372, the same way for both; a push to main starts no CI run); a failed one files
one high-priority ticket naming the failing tests, and sends one push. A newer run is handled once as well.
Each new finished run is first saved to nightly_result.json (finish time, passed, job count, then the ticket) for the
daily summary (#2338): Gitea's record of it can vanish when a merge to main swaps the schedule.
"""
from __future__ import annotations

import json
import pathlib
import re
import sqlite3
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import state_file as saver  # noqa: E402 - sits next to this file

STATE = HERE / "nightly_guard_state.json"
RESULT = "nightly_result.json"  # next to the state file; daily_summary_nightly.py reads it
DB = r"file:C:\gitea\data\gitea.db?mode=ro"
FAILED = re.compile(r"(?:FAILED|ERROR) (tests/\S+)")


def newest_finished():
    """(run id, status, [failed job ids], finish epoch, job count) of the newest finished scheduled ci.yml run."""
    db = sqlite3.connect(DB, uri=True, timeout=30)
    try:
        row = db.execute("select r.id, r.status, r.stopped from action_run r join repository p on p.id=r.repo_id where p.lower_name='arvex' "
                         "and r.workflow_id='ci.yml' and r.event='schedule' and r.status in (1,2,3) order by r.id desc limit 1").fetchone()
        if not row:
            return None
        jobs = [j for (j,) in db.execute("select id from action_run_job where run_id=? and status in (2,3)", (row[0],))]
        (total,) = db.execute("select count(*) from action_run_job where run_id=?", (row[0],)).fetchone()
    finally:
        db.close()
    return row[0], row[1], jobs, row[2], total


def save_result(path: pathlib.Path, result: dict) -> None:
    """Best effort (temp file + swap, lesson 26): a disk that can't be written must not stop the ticket for a failed run."""
    saver.save(path, result)


def check(call, log, push, newest=newest_finished, read=None, state_file: pathlib.Path = STATE):
    found = newest()
    if not found:
        return None
    run, status, jobs, stopped, total = found
    try:
        done = json.loads(state_file.read_text(encoding="utf-8")).get("run")
    except (OSError, ValueError):
        done = None
    if isinstance(done, int) and run <= done:  # an older run must not replace a newer result
        return None
    number = None
    result = {"run": run, "at": stopped, "passed": status == 1, "jobs": total, "ticket": None}
    save_result(state_file.with_name(RESULT), result)  # before Gitea is called, so a failing call can't lose it
    if status != 1:  # 2 failed, 3 cancelled: both count as failed
        if read is None:
            from ci_retry import job_log as read
        names = []
        for job in jobs:
            try:
                names += FAILED.findall(read(job))
            except OSError:
                continue
        names = list(dict.fromkeys(names))
        ids = {lb["name"]: lb["id"] for page in (1, 2, 3) for lb in call("GET", f"/labels?limit=50&page={page}")}
        mile = {m["title"]: m["id"] for m in call("GET", "/milestones?state=open&limit=30")}.get("Office wiring")
        listed = "\n".join(f"- `{n}`" for n in names[:60]) or "- no test name found in the log: read the run"
        body = (f"The scheduled full test run failed (run {run}). Pull requests only run a smoke check (#2290), so fix this "
                f"first: nothing else shows the break.\n\nFailing ({len(names)}):\n{listed}\n\nDone when the full tests "
                "pass again on main. Find the merge that broke each one.\n\nETA: likely the same day (estimate).")
        issue = call("POST", "/issues", {"title": f"Nightly tests failed: {len(names)} failing on main", "body": body, "milestone": mile,
                                         "labels": [ids[n] for n in ("bug", "office-queue", "priority: high", "opus") if n in ids]})
        number = issue["number"]
        log(f"nightly tests failed: filed #{number}")
        save_result(state_file.with_name(RESULT), {**result, "ticket": number})
        push("ARVEX nightly tests", f"{len(names)} test(s) failed on main in the scheduled full run. Ticket {number} is first in the queue.")
    state_file.write_text(json.dumps({"run": run, "ticket": number}), encoding="utf-8")
    return number
