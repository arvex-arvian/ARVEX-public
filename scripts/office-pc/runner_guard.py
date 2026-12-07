"""Runner guard (#1498): push Dilshan within 15 minutes when the office can't run jobs.

Run by the Delivery Lead every 10 minutes (plain script, no Claude). Each problem is pushed once per two hours:
- a runner that isn't disabled hasn't checked in for 10 minutes (offline: its task died, the PC is asleep);
- a runner failed 4 or more jobs in under 90 seconds each, none with a step that passed, in the last 30 minutes
  (broken: e.g. "Docker Desktop is unable to start" on PRIVATE, 10 Nov). The push names what those jobs' logs
  say (#2349);
- no job at all finished (passed, failed or cancelled) in the last 30 minutes while PRs are open and a job has waited
  or run for all of those 30 minutes (the office is stuck; #1859).

Merges that stop, an empty queue and stale sent-back PRs are in digest_guard.py (#1515).
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import sqlite3
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # loaded by file path, not as a package
import private_report  # noqa: E402 - sits next to this file
import state_file  # noqa: E402 - sits next to this file

try:  # it writes the drain marks (#1703); not copied to office-tools means no drain runs, so none is hidden
    import gentle_runner  # noqa: E402
except ImportError:
    gentle_runner = None

try:  # reads the fast-failed jobs' logs (#2349); not copied to office-tools: the push says the logs weren't read
    import job_failures  # noqa: E402
except ImportError:
    job_failures = None

try:  # the Docker guard's runners: its pause disables all of their tasks (#1687), not only the ones it stopped
    from docker_rerun import TASKS as DOCKER_RUNNERS  # noqa: E402
except ImportError:
    DOCKER_RUNNERS = {}

DB = r"file:C:\gitea\data\gitea.db?mode=ro"
DOCKER_STATE = pathlib.Path(__file__).resolve().parent / "docker_guard_state.json"  # written by docker_guard.py
BATTERY_STATE = pathlib.Path(__file__).resolve().parent / "battery_guard_state.json"  # written by battery_guard.py
MODE_STATE = pathlib.Path(r"C:\gitea\office-tools\light_mode_state.json")  # gentle_runner.py's drain marks (#1703)
OFFLINE = 10 * 60
FAST_FAIL = 90
RUNBOOK_SECTION = "Runner broken"  # heading of the recovery section in docs/office-runbook.md
LOGS_READ = 8  # fast-failed job logs read per broken runner a round
KINDS = {"docker": "Docker down", "timeout": "Gitea timeout", "real": "failed in its own steps", None: "log unreadable"}
WINDOW = 30 * 60
REPEAT = 2 * 3600
# Jobs waiting (5) since before the window, or running (6) since before it. `status in` keeps SQLite on Gitea's status
# index, so only unfinished jobs are read, never the whole history (#1526); no INDEXED BY, so a missing index is slow,
# not a crash every round.
STALLED = ("select count(*) from action_run_job "
           "where status in (5,6) and ((status=5 and created<=?) or (status=6 and started<=?))")


def paused_runners(path: pathlib.Path = DOCKER_STATE, battery_path: pathlib.Path = BATTERY_STATE) -> set[str]:
    """Runners stopped on purpose: by the Docker guard (#1533, a planned Docker pause or a Docker outage) or by the
    battery guard (#1655, low battery). Each already told Dilshan, so they are not offline or stuck here.

    A Docker pause holds every runner of DOCKER_RUNNERS, the same as the alarm's check (runner_pause.py), even one
    missing from its list because its /End failed when it wasn't running (#1703). It is read the way the guard
    writes it, so a full disk that left only the `.bak` still holds the pause (#1647)."""
    out: set[str] = set()
    docker = state_file.load(path, read_only=True)
    if docker.get("paused_by"):
        out |= set(docker.get("runners") or []) | set(DOCKER_RUNNERS)
    try:
        st = json.loads(battery_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if isinstance(st, dict) and st.get("paused_by"):
        out |= set(st.get("runners") or [])
    return out


def draining_runners(path: pathlib.Path | None = None, now: float | None = None) -> set[str]:
    """Runners gentle_runner.py is draining for a light/full mode restart (#1703): paused on purpose until the mark's
    end time, so not offline. Only `offline:` is skipped for them: a draining runner still finishes jobs, so its fast
    failures and a stuck office are still found. An ended or malformed mark hides nothing. PRIVATE's own pause
    (#1665, private_report.py) counts the same while its report is fresh."""
    now = time.time() if now is None else now
    reported = private_report.planned(private_report.load(), now)  # PRIVATE's own pause, under 15 min old (#1665)
    if gentle_runner is None:
        return reported
    return reported | set(gentle_runner.live_drains(state_file.load(path or MODE_STATE, read_only=True), now))


def log_causes(db, tasks: list[int]) -> str:
    """What the logs of a runner's fast-failed jobs say, by job_failures.classify (#2349): "Logs: 3 Docker down,
    1 log unreadable (tasks 8, 7, 6, 5)." #2162 closed with nobody having read the failed jobs, so the same red came
    back on 2 Dec with no cause to go on. Only the kind is said, never a log line, so no job output reaches a push.
    A log that can't be read counts as unreadable: it never stops the alarm or the round. `tasks` come newest first,
    so a cause that changed partway (own steps, then Docker down) is said as it is now."""
    if job_failures is None:
        return "Logs not read: job_failures.py is not next to this file."
    kinds: dict[str | None, int] = {}
    for tid in tasks[:LOGS_READ]:
        try:
            row = db.execute("select log_filename from action_task where id=?", (tid,)).fetchone()
            tail = job_failures.read_tail(row[0]) if row and row[0] else None
        except (sqlite3.Error, OSError, ValueError):  # no such column, a log on another drive (commonpath): unread
            tail = None
        kind = job_failures.classify(tail) if tail else None
        kinds[kind] = kinds.get(kind, 0) + 1
    said = ", ".join(f"{n} {KINDS[k]}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
    more = f" and {len(tasks) - LOGS_READ} more" if len(tasks) > LOGS_READ else ""
    return f"Logs: {said} (tasks {', '.join(map(str, tasks[:LOGS_READ]))}{more})."


def problems(call, now: float | None = None, db_path: str = DB, paused: set[str] | None = None,
             draining: set[str] | None = None) -> list[tuple[str, str]]:
    now = time.time() if now is None else now
    paused = paused_runners() if paused is None else paused
    draining = draining_runners(now=now) if draining is None else draining
    with contextlib.closing(sqlite3.connect(db_path, uri=True, timeout=20)) as db:
        return _problems(db, call, now, paused, draining)


def _problems(db, call, now: float, paused: set[str], draining: frozenset[str] | set[str] = frozenset()
              ) -> list[tuple[str, str]]:
    out = []
    runners = db.execute("select id, name, is_disabled, last_online from action_runner "
                         "where (deleted is null or deleted=0) and last_online > ?", (now - 3 * 86400,)).fetchall()  # retired ones drop out
    for rid, name, disabled, last in runners:
        if disabled or name in paused:  # stopped on purpose: the Docker guard already told Dilshan
            continue
        if now - last > OFFLINE and name not in draining:  # a planned drain (#1703) is not an outage
            # PRIVATE's watchdog (#2358) restarts it within minutes: still down here, its thread has to look
            todo = " Open the PRIVATE thread and type: restart the runner." if name == "PRIVATE" else ""
            out.append((f"offline:{name}", f"Runner {name} has been offline for {int((now - last) // 60)} minutes.{todo}"))
        # Read by the task's `updated` index: only the last half hour's tasks. Without it SQLite walked every task
        # the runner ever ran (12,000 for DILSHAN-2) and looked up each job: 16 s on a quiet disk, and it froze
        # whole rounds on a busy one (#1526). A job that stopped in the window had its task updated in it too.
        # Only a job with no step that passed (status 1): a dead Docker or runner fails before checkout. A merge
        # conflict check, ruff or changelog check that fails in seconds after checkout passed is the PR, not the
        # runner, and four of those could make a runner look broken (#1912). action_task_step is indexed by task_id.
        fast = db.execute("select t.id from action_task t indexed by IDX_action_task_updated "
                          "join action_run_job j on j.id=t.job_id "
                          "where t.updated>? and t.runner_id=? and j.status=2 and j.stopped>? and j.stopped<=? "
                          "and (j.started=0 or j.stopped-j.started<?) "
                          "and not exists (select 1 from action_task_step s where s.task_id=t.id and s.status=1)",
                          (int(now - WINDOW), rid, int(now - WINDOW), int(now), FAST_FAIL)).fetchall()
        if len(fast) >= 4:
            out.append((f"broken:{name}", f"Runner {name} failed {len(fast)} jobs in under {FAST_FAIL} s each, before any "
                                          "step passed, in the last 30 minutes (Docker or the runner is broken there). "
                                          f"{log_causes(db, sorted((t for t, in fast), reverse=True))} Recovery: "
                                          f"docs/office-runbook.md, '{RUNBOOK_SECTION}'."))
    # Any job that ended (passed, failed or cancelled) shows the runners are alive; failures have their own checks
    # (broken:), so a window of only failed jobs is not "stuck" (#1559).
    # By the `updated` index, so only the last half hour's rows are read, not every passed job ever (#1526).
    finished = db.execute("select count(*) from action_run_job indexed by IDX_action_run_job_updated "
                          # status 1, 2, 3: success, failure, cancelled (written out, so the query is one constant)
                          "where updated>? and status in (1,2,3) and stopped>? and stopped<=?",
                          (int(now - WINDOW), int(now - WINDOW), int(now))).fetchone()[0]
    open_prs = call("GET", "/pulls?state=open&limit=50")
    if finished == 0 and open_prs and not paused:  # no job can finish while the runners are paused
        # Only stuck when a job has waited (5) or run (6) for the whole window: open PRs waiting on a review, a person
        # or the merge helper with no job queued are a quiet office, not a stalled one (#1859).
        stalled = db.execute(STALLED, (int(now - WINDOW), int(now - WINDOW))).fetchone()[0]
        if stalled:
            out.append(("stuck", f"No office job finished in 30 minutes while {stalled} job(s) waited or ran and "
                                 f"{len(open_prs)} PRs are open."))
    # Approved PRs not merging, an empty queue and stale sent-back PRs moved to digest_guard.py (#1515), which
    # sends them as one combined push. Kept here they reached Dilshan twice.
    return out


def check(call, push, log, state: dict, now: float | None = None, db_path: str = DB) -> list[str]:
    now = time.time() if now is None else now
    told = state.setdefault("runner_guard", {})
    found = problems(call, now, db_path)
    state["runner_now"] = sorted(key for key, _ in found)  # what is wrong this round, for the page and red_tickets
    state["runner_why"] = {key: text for key, text in found if key.startswith("broken:")}  # with its logs (#2349)
    sent = []
    for key, text in found:
        if now - told.get(key, 0) < REPEAT:
            continue
        told[key] = now
        push("ARVEX office problem", text)
        log(f"RUNNER GUARD {text}")
        sent.append(key)
    return sent
