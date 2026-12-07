"""The Docker guard's runners and the re-run of failed check jobs after a pause, moved out of docker_guard.py (#1778).

docker_guard.py re-exports every name here, TASKS too (#1557: the alarm's runner tasks must match it).
"""
from __future__ import annotations

import sqlite3

TASKS = {"DILSHAN-2": "ARVEX runner 2", "DILSHAN-3": "ARVEX runner 3"}  # runner name -> its scheduled task
NEVER_RERUN = {"publish-release.yml", "office-release.yml", "office-automerge.yml"}
EARLY = 15 * 60  # jobs that failed this long before the guard noticed are re-run too
HOLD = ("/DISABLE", "/ENABLE")  # docker_guard.schtask runs these as `schtasks /Change /TN <task> <flag>` (#1687)


def hold(names, action: str, run_task, log) -> None:
    """#1687: a paused runner's task is disabled too, so no logon, wake or helper's /Run starts it; every start
    enables it first. A failure is only logged: runner_start.py still holds the pause while the task stays enabled."""
    for name in names:
        if not run_task(action, TASKS[name]):
            log(f"could not {action[1:].lower()} {TASKS[name]}")


def runner_ids(db) -> dict[int, str]:
    rows = db.execute("select id, name from action_runner where (deleted is null or deleted=0)").fetchall()
    return {rid: name for rid, name in rows if name in TASKS}


def busy(db) -> int:
    ids = runner_ids(db)  # filtered here, not in the SQL, so every query stays a fixed string (Bandit B608)
    return sum(rid in ids for (rid,) in db.execute("select runner_id from action_task where status=6"))


def open_heads(call) -> set[str]:
    heads, page = set(), 1
    while True:
        batch = call("GET", f"/pulls?state=open&limit=50&page={page}")
        heads |= {p["head"]["sha"] for p in batch}
        if len(batch) < 50:
            return heads
        page += 1


def to_rerun(db, since: float, heads: set[str]) -> list[int]:
    """Runs with a job that failed on these runners since `since`, still worth running again."""
    ids = runner_ids(db)
    rows = db.execute(
        "select distinct r.id, r.workflow_id, r.event, r.commit_sha, t.runner_id from action_run_job j "
        "join action_run r on r.id=j.run_id join action_task t on t.job_id=j.id "
        "where j.status=2 and j.stopped>=?", (int(since),)).fetchall()
    out = set()
    for run_id, workflow, event, sha, runner in rows:
        if runner not in ids or workflow in NEVER_RERUN:
            continue
        if event.startswith("pull_request") and sha not in heads:
            continue  # the PR moved on or closed: its new head has its own runs
        later = db.execute("select count(*) from action_run where workflow_id=? and commit_sha=? and id>? and status=1",
                           (workflow, sha, run_id)).fetchone()[0]
        if not later:
            out.add(run_id)
    return sorted(out)


def rerun(call, db_path: str, since: float) -> tuple[list[int], list[int]]:
    """Re-runs the failed check runs since `since`. Returns (re-run, could not be re-run)."""
    done, failed = [], []
    for run_id in to_rerun(sqlite3.connect(db_path, uri=True, timeout=20), since, open_heads(call)):
        try:
            call("POST", f"/actions/runs/{run_id}/rerun-failed-jobs")
            done.append(run_id)
        except Exception:  # noqa: BLE001 - one run that can't be re-run must not stop the rest; it is reported
            failed.append(run_id)
    return done, failed


def rerun_from(st: dict, now: float) -> float:
    """Docker died up to a round before the first refusal, and the pause comes a round after it."""
    return min(st.get("first_dead", now), st.get("since", now)) - EARLY


def rerun_report(call, db_path: str, since: float) -> str:
    """Re-runs and says what happened. Called after the state is saved: a Gitea error can't keep the office paused."""
    try:
        done, failed = rerun(call, db_path, since)
    except Exception as e:  # noqa: BLE001 - Gitea or its DB failing must still reach Dilshan
        return f"the failed check runs were not re-run ({type(e).__name__}: {e}). Re-run them in Gitea."
    return f"{len(done)} failed check run(s) started again" + (
        f", {len(failed)} could not be re-run (runs {', '.join(map(str, failed))})." if failed else ".")
