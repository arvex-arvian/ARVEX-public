"""Delivery Lead (#1477, #1476): the only one that hands PRs to the merge helper, one at a time, in order.

Plain script, no Claude. Run once every 10 minutes by the scheduled task "ARVEX delivery lead", so it never waits in
the runner queue and doesn't depend on a Claude session staying open.

Each run:
0. An approved PR that is not mergeable and that git can't merge alone loses ready-to-merge (it keeps merge-conflict),
   so the conflict fixer works on it and the approver looks again once it is clean (#1562).
1. If the merge helper's plan (live_plan.json) still holds a PR, wait for it. A PR stuck there for an hour (STUCK) gets one
   push to Dilshan, leaves the plan (the helper reads drop-<n>.txt) with a comment, and the next approved PR is
   handed over in the same pass (#1562). It is handed over again an hour later even on the same head (#1555).
2. Pick the next approved PR (label ready-to-merge, base main, green CI is checked by the helper):
   priority: high first, then the one that touches the fewest files other open PRs also touch, then the oldest.
   Hand it over as add-<n>.json. The helper catches it up with main and merges it. A PR whose Approval gate is red
   on its head is skipped, with one note per head, so it can't stall the line (#1658).
3. For open PRs that clash with main but that git can merge alone, merge main into the branch and push (no force),
   at most once per PR every 2 hours. Real conflicts keep the merge-conflict label for the conflict fixer.
4. Write a short state line to C:\\gitea\\log\\delivery-lead.log.

Once a round has run ROUND_BUDGET (3 minutes), the git work in 0 and 3 and in the fresh rounds waits for the next round
and is logged as "skipped: round budget"; the merge step still runs (#1653). Once it has run GUARD_BUDGET (4 minutes),
the optional guards wait too and none of their Gitea calls starts (#2187). The alarms (runner guard, promise guard,
digest, red tickets) keep the later ALERT_BUDGET line (7.5 minutes); the digest, red tickets, state save and heartbeat
always run, so the round ends before the 10-minute red (#1689).

The rule stays: only PRs the approver approved (ready-to-merge) are handed over, and the helper merges only on green CI.

The round, the merge line, the catch-up and the guards sit in lead_round.py, lead_merge.py, lead_git.py and
lead_guards.py next to this file (#1778); the functions below keep their names and read this file's globals.
"""
import datetime as dt  # noqa: F401 - tests read delivery_lead.dt
import os
import pathlib
import subprocess  # noqa: F401 - lead_calls reads it here, so tests patch delivery_lead.subprocess
import sys
import tempfile  # noqa: F401 - tests patch delivery_lead.tempfile.mkdtemp
import time

sys.path.insert(0, r"C:\gitea\office-tools")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # the guards sit next to this file
import git_auth  # noqa: E402,F401 - lead_calls reads it here
import lead_calls  # noqa: E402
import lead_git  # noqa: E402
import lead_guards  # noqa: E402
import lead_merge  # noqa: E402
import lead_round  # noqa: E402
import state_file  # noqa: E402
from import_bundles import AUTH, call  # noqa: E402,F401 - lead_calls reads AUTH here
from lead_guards import when  # noqa: E402,F401 - re-exported
from lead_merge import label_names  # noqa: E402,F401 - re-exported
from module_view import ModuleView  # noqa: E402

HERE = pathlib.Path(r"C:\gitea\office-tools")
LOG = pathlib.Path(r"C:\gitea\log\delivery-lead.log")
STATE = HERE / "delivery_lead_state.json"
REPO = r"C:\gitea\work\delivery-lead"  # its own clone, so it never fights another job over the working tree
CATCH_UP_GAP = 2 * 3600
STUCK = 60 * 60  # #2200: longer than CI's 45-minute limit plus time in the runner queue
ROUND_LIMIT = 15 * 60
# #1653, #1689: after ROUND_BUDGET no new git work starts, after GUARD_BUDGET no optional guard or its Gitea call
# starts, after ALERT_BUDGET no alarm or its Gitea call starts. The worst case (about 9 minutes, under the 10-minute
# red) is worked out in lead_round.py above `budgeted`; a busy round usually ends near 5 minutes.
ROUND_BUDGET = 3 * 60
GUARD_BUDGET = 4 * 60  # #2187: was 7.5 min
ALERT_BUDGET = 7 * 60 + 30  # #2187: the alarms keep the old line, so a busy round still raises them. #2080: a guard's
# last Gitea call and its push can still end after it
GUARD_STEP_BUDGET = 60  # #2187: one guard's own Gitea calls stop after this; the rest waits a round
CONFLICT_BUDGET = 90  # #2187: the conflict guard stops starting new PRs after this (27 Nov: 194 s)
GIT_TIMEOUT = 60  # #1653: one hung fetch, merge or push must not eat the round
PUSH_TIMEOUT = 30  # #2080: one hung notify.py must cost one step, not the round
push_hung = []  # #2080: set by a push that timed out; the round's later pushes then skip. Each round clears it
WINDOWS = os.name == "nt"
ARVEX_PYTHON = pathlib.Path(r"C:\Users\dilsh\ARVEX\.venv\Scripts\python.exe")
DISK_GUARD = pathlib.Path(r"C:\Users\dilsh\ARVEX\scripts\disk_guard.py")


def log(msg):
    line = f"{time.strftime('%d %b %H:%M')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def kill_tree(proc):
    return lead_calls.kill_tree(LIVE, proc)


def git(*args, cwd=REPO, timeout=GIT_TIMEOUT):
    return lead_calls.git(LIVE, *args, cwd=cwd, timeout=timeout)


def push(title, msg):
    """True when notify.py sent it; False when it failed or hung past PUSH_TIMEOUT (#1655, #2080)."""
    return lead_calls.push(LIVE, title, msg)


def runner_drain():
    """(pause, resume) for the battery guard (#1655): #1617's light mode, which lets running jobs finish, through
    gentle_runner.py's non-blocking drain(names)/undrain(names) (#2289, runner_mode_async.py). (None, None) when
    gentle_runner.py is missing or has no drain; the battery guard then pushes "pausing needed"."""
    try:
        import docker_guard
        import gentle_runner
    except ImportError:
        return None, None
    drain, undrain = getattr(gentle_runner, "drain", None), getattr(gentle_runner, "undrain", None)
    if drain is None or undrain is None:
        return None, None
    names = list(docker_guard.TASKS)
    return (lambda: drain(names)), undrain


def open_prs():
    out, page = [], 1
    while True:
        batch = call("GET", f"/pulls?state=open&limit=50&page={page}")
        out += batch
        if len(batch) < 50:
            return out
        page += 1


def stop_round(step=None):
    """#1571: a round ended by the timer never reaches its own state write, so record its length here. Otherwise the
    speed guard keeps reading the last fast round. #2080: `step` is the step that was running, named in the log line,
    since a stopped round never writes its "round took" line with the slow steps."""
    try:
        # #1647: never in place, so a full disk can't zero the file. No push: a hung push would keep a stuck round
        # alive, and the round's own load already reported a broken file
        st = state_file.load(STATE, log)
        st["round_seconds"] = ROUND_LIMIT
        state_file.save(STATE, st, log)
    except Exception:  # noqa: BLE001 - the round is ending anyway
        pass
    log(f"ROUND STOPPED after {ROUND_LIMIT // 60} minutes: it was stuck" + (f" in {step}" if step else ""))
    os._exit(3)


LIVE = ModuleView(globals())  # #1778: the helpers read this file's globals through it, so patched ones take effect


def files_of(n):
    return lead_merge.files_of(LIVE, n)


def order(ready, prs):
    return lead_merge.order(LIVE, ready, prs)


def drop_conflicted(prs, busy=(), out_of_time=lambda: False):
    return lead_merge.drop_conflicted(LIVE, prs, busy, out_of_time)


def release_stuck(plan, pending, state, prs, now):
    return lead_merge.release_stuck(LIVE, plan, pending, state, prs, now)


def red_gate(p):
    return lead_merge.red_gate(LIVE, p)


def merge_step(plan, pending, state, prs, now):
    return lead_merge.merge_step(LIVE, plan, pending, state, prs, now)


def ensure_clone():
    return lead_git.ensure_clone(LIVE)


def catch_up_clean(prs, state, out_of_time=lambda: False):
    return lead_git.catch_up_clean(LIVE, prs, state, out_of_time)


def audit_merged(state, gitea=None):
    return lead_guards.audit_merged(LIVE, state, gitea)


def main(clock=time.time):
    return lead_round.main(LIVE, clock)


if __name__ == "__main__":
    main()
