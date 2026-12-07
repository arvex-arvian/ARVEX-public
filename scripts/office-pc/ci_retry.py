"""One automatic re-run for a test run the machine killed (27 Nov: 25-minute limit under load, Docker errors).

Run by delivery_lead.py every round. For each open PR, a failed `CI /` job whose log ends in a time limit or a Docker
error is re-run, once per run. A job whose tests really failed is left alone. No Claude. Moved into the repo
from DILSHAN's office-tools folder (#2137); lead_guards.after_merge runs it as the "ci retry" step.

A log read is not a budgeted Gitea call, so each job's log is read once ever, at most READS a round, and none
starts once `out_of_time()` (the round budget): 15 red PRs on a slow Gitea can't add 15 reads every round.
"""
import re
import urllib.request

MACHINE = ("context deadline exceeded", "failed to inspect exec", "Error response from daemon",
           "dockerDesktopLinuxEngine")
READS = 3  # log reads a round, 30 s each at worst
KEPT = 200  # run and job ids remembered


def job_log(job_id):
    from import_bundles import API, AUTH  # here, not at the top: it reads the bot token when imported

    name, value = AUTH.split(":", 1)
    req = urllib.request.Request(f"{API}/actions/jobs/{job_id}/logs", headers={name: value.strip()})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def machine_killed(text):
    errors = [line for line in text.splitlines() if "##[error]" in line]
    return any(mark in line for line in errors for mark in MACHINE)


def check(call, log, state, read=job_log, limit=3, out_of_time=lambda: False):
    done = state.setdefault("ci_retry", [])  # runs re-run
    checked = state.setdefault("ci_retry_read", [])  # jobs whose log was read, re-run or not
    started, reads = [], 0
    for pr in call("GET", "/pulls?state=open&limit=50"):
        statuses = call("GET", f"/commits/{pr['head']['sha']}/status").get("statuses") or []
        latest = {}
        for s in statuses:
            latest.setdefault(s["context"], s)
        for context, s in latest.items():
            m = re.search(r"/runs/(\d+)/jobs/(\d+)", s.get("target_url") or "")
            if not context.startswith("CI /") or s.get("status") != "failure" or not m:
                continue
            run, job = int(m.group(1)), int(m.group(2))
            if run in done or job in checked or len(started) >= limit or reads >= READS or out_of_time():
                continue
            reads += 1
            checked.append(job)  # before the read: a log that hangs costs one round, not every round
            if not machine_killed(read(job)):
                continue
            done.append(run)  # before the call: a re-run that errors is not tried for ever
            call("POST", f"/actions/runs/{run}/rerun-failed-jobs")
            started.append(run)
            log(f"ci retry: PR #{pr['number']} run {run} was killed by the machine, re-running once")
    del done[:-KEPT]
    del checked[:-KEPT]
    return started
