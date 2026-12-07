"""Burn guard (#1458): stop the office when Claude usage climbs but nothing merges.

On 6-7 Nov about 48% of the week's usage went overnight on reviews that hit their turn limit, failed and ran again,
with almost no merges. This check runs from the Delivery Lead every 10 minutes (plain script, no Claude):

In the last WINDOW hours, count the finished Claude role jobs (developer, reviewers, approver, fix rounds ...) and
how many failed, and count the merged PRs. If at least MIN_JOBS role jobs ran, at least FAIL_SHARE of them failed,
and nothing merged, then usage is being spent without output: open a ticket with the office-paused label (the
manager starts nothing new; running work is never cancelled) and push Dilshan once. It does nothing while the office
is already paused. Removing the label resumes the office.

#1903: a job that failed because Gitea timed out or refused a call (job_failures.py) says nothing about the work, so
it counts as neither a role job nor a failure. Its job is re-run alone, 2, 4 and 8 minutes after it stopped (not
while the office is paused); once its 3 re-runs are used it counts as a real failure. Cancelled jobs are counted for
the summary only.

#1986: a job that failed because Docker was down is counted apart too, neither a role job nor a failure, and not
re-run here (docker_guard re-runs check jobs only after a pause of its own). It is known by the runner's last log
lines (job_failures.py) or, as the 23 Nov hot fix did, by having failed after DOCKER_STALL seconds: the outage's jobs
all died there, so that rule stays as a fallback for logs that can't be read.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import time
import urllib.error
from dataclasses import dataclass, field

import bug_milestone
import job_failures

DB = r"file:C:\gitea\data\gitea.db?mode=ro"
WINDOW = 2 * 3600
MIN_JOBS = 8
FAIL_SHARE = 0.5
DOCKER_STALL = (415, 425)  # #1986: the 23 Nov outage's jobs failed after this many seconds (hot fix)
MIN_SECONDS = 60  # a role job shorter than this never reached Claude
ROLES = ("developer", "code-reviewer", "security-reviewer", "qa-tester", "approver", "fix", "product-manager",
         "solution-architect", "designer", "wrap-up", "ideas", "triage", "follow-up-builder")
PAUSED_LABEL = "office-paused"


@dataclass
class Burn:
    jobs: int      # role jobs that ran, without the Gitea timeouts
    failed: int    # real failures
    merged: int
    timeouts: int = 0    # failed on a Gitea timeout or refused call, re-runs left
    cancelled: int = 0
    retry: list = field(default_factory=list)  # (run id, job id, stopped, re-runs so far) of those timeouts
    docker: int = 0  # failed because Docker was down (#1986)

    @property
    def burning(self) -> bool:
        return self.jobs >= MIN_JOBS and self.merged == 0 and self.failed >= FAIL_SHARE * self.jobs

    def line(self) -> str:
        return (f"last {WINDOW // 3600} h: {self.jobs} Claude role jobs, {self.failed} real failures, "
                f"{self.timeouts} Gitea timeouts/refused, {self.docker} Docker down, {self.cancelled} cancelled, "
                f"{self.merged} PRs merged")


def all_labels(call) -> dict[str, int]:
    """Every label's id. Gitea gives 50 a page, so read until a short page (20 pages at most)."""
    out: dict[str, int] = {}
    for page in range(1, 21):
        batch = call("GET", f"/labels?limit=50&page={page}")
        out.update({lb["name"]: lb["id"] for lb in batch})
        if len(batch) < 50:
            break
    return out


def measure(now: float | None = None, db_path: str = DB, state: dict | None = None,
            read_tail=job_failures.read_tail) -> Burn:
    now = time.time() if now is None else now
    with contextlib.closing(sqlite3.connect(db_path, uri=True, timeout=20)) as db:
        return _measure(db, now, {} if state is None else state, read_tail)


def _measure(db, now: float, state: dict, read_tail) -> Burn:
    since = int(now - WINDOW)
    roles = json.dumps(ROLES)
    rows = db.execute(
        # Read by the `updated` index: only the last hours' rows, not every job ever run (#1526: 3 s -> 0.1 s, and
        # far more on a busy disk). A job that stopped after `since` was also updated after it.
        "select id, run_id, status, log_filename, stopped, started from action_run_job indexed by IDX_action_run_job_updated "
        "where updated>? and name in (select value from json_each(?)) "
        # Only jobs that ran a minute or more: a job that fails in seconds (Docker down, 11 Nov #1542) never reached
        # Claude, so it spent no usage and must not pause the office.
        "and status in (1,2) and stopped>? and stopped<=? and started>0 and stopped-started>=?",
        (since, roles, since, int(now), MIN_SECONDS)).fetchall()
    cancelled = db.execute(
        # `stopped` can be 0 for a job cancelled before it started, so this window is the `updated` time
        "select count(*) from action_run_job indexed by IDX_action_run_job_updated "
        "where updated>? and updated<=? and status=3 and name in (select value from json_each(?))",
        (since, int(now), roles)).fetchone()[0]
    used = state.get("timeout_retries", {})
    jobs = failed = timeouts = docker = 0
    retry = []
    for job_id, run_id, status, log_filename, stopped, started in rows:
        if status == 2 and DOCKER_STALL[0] <= stopped - started <= DOCKER_STALL[1]:
            kind = "docker"  # the hot-fix rule comes first: whatever the log says, the outage's jobs died here
        else:
            kind = job_failures.classify(read_tail(log_filename)) if status == 2 else ""
        if kind == "docker":
            docker += 1
            continue
        if kind == "timeout":
            n = used.get(str(job_id), [0])[0]
            if n < job_failures.MAX_RETRIES:
                timeouts += 1
                retry.append((run_id, job_id, stopped, n))
                continue
        jobs += 1
        failed += status == 2
    merged = db.execute("select count(*) from pull_request where has_merged=1 and merged_unix>? and merged_unix<=?",
                        (since, int(now))).fetchone()[0]
    return Burn(jobs, failed, merged, timeouts, cancelled, docker=docker, retry=retry)


def is_paused(call, labels: dict[str, int]) -> bool:
    # only asked once the label exists: Gitea drops an unknown label filter and lists every open issue
    return PAUSED_LABEL in labels and bool(call("GET", f"/issues?state=open&type=issues&labels={PAUSED_LABEL}&limit=1"))


def retry_timeouts(call, log, burn: Burn, state: dict, now: float) -> int:
    """Re-run the due timed-out jobs one by one (never the real failures of the same run). A Gitea refusal (HTTP
    error) skips that job; a timeout or lost connection stops the round. The next round tries again."""
    used = state.setdefault("timeout_retries", {})
    for key in [k for k, (_, at) in used.items() if now - at > 2 * WINDOW]:
        del used[key]
    started = 0
    for run_id, job_id, stopped, n in burn.retry:
        if not job_failures.retry_due(stopped, n, now):
            continue
        try:
            call("POST", f"/actions/runs/{int(run_id)}/jobs/{int(job_id)}/rerun")
        except urllib.error.HTTPError as err:  # e.g. 4xx while sibling jobs still run: skip this job only
            log(f"burn guard: Gitea refused the re-run of job {job_id} (HTTP {err.code}), next round")
            continue
        except Exception as err:  # noqa: BLE001 - Gitea is slow, which is why we are here
            log(f"burn guard: re-run of job {job_id} failed ({type(err).__name__}), next round")
            break
        used[str(job_id)] = [n + 1, now]
        started += 1
    if started:
        log(f"burn guard: re-ran {started} job(s) that failed on a Gitea timeout")
    return started


def check(call, push, log, state: dict, now: float | None = None, db_path: str = DB) -> str:
    """One check. Returns what it did: "ok", "paused #N" or "already paused"."""
    now = time.time() if now is None else now
    burn = measure(now, db_path, state)
    if not burn.burning:
        if burn.timeouts or burn.cancelled or burn.docker:
            log(f"burn guard: {burn.line()}")  # Dilshan's summary: real, timeout/refused, Docker down, cancelled apart
        if any(job_failures.retry_due(stopped, n, now) for _, _, stopped, n in burn.retry):
            # a re-run starts a Claude job, so it must not undo a pause (handbook lesson 30)
            if not is_paused(call, all_labels(call)):
                retry_timeouts(call, log, burn, state, now)
        return "ok"
    labels = all_labels(call)
    if PAUSED_LABEL not in labels:  # a new Gitea doesn't have it yet, so nothing can be paused
        labels[PAUSED_LABEL] = call("POST", "/labels", {"name": PAUSED_LABEL, "color": "#b60205"})["id"]
    elif is_paused(call, labels):
        return "already paused"
    n = call("POST", "/issues", {
        "title": "Pause: usage climbing with no merges (burn guard)",
        "labels": [labels[PAUSED_LABEL]],
        "body": f"Automatic, #1458. {burn.line()}. The office is paused so usage isn't spent on work that doesn't "
                "land. Running jobs finish. Find why the jobs fail (turn limits, a broken check, a dead watcher), "
                "fix it, then remove the label to resume.",
        **bug_milestone.milestone_field(call, log, "burn guard")})["number"]  # #2275: every office ticket has one
    push("ARVEX office paused", f"Usage was climbing with nothing merging ({burn.line()}), so I paused the office. "
                                f"Ticket {n}.")
    log(f"BURN GUARD paused the office: {burn.line()} (#{n})")
    state["burn_paused"] = time.time()
    return f"paused #{n}"
