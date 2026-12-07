"""What the office's role jobs cost, read from their Gitea logs (#1711). Moved out of scripts/office_dashboard.py,
which re-exports every name here. gitea_get, gitea_job_log and WARNINGS are looked up on that module, where tests
patch them."""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from office_dashboard_base import dash, role_of, when, write_atomic
from office_dashboard_gitea import job_total

COST_LOG = re.compile(r"Estimated cost of this (\S+) run: \$(\d+(?:\.\d+)?)")
# What scripts/office_ci_triage.py prints in the revise job (#2133): one line per local brain job.
SAVED_LOG = re.compile(r"Local brain: ([\w-]+) ran (rules|local|claude) \(.*?\), saved about (\d+) Claude tokens")
LOG_FAILS = 5  # logs in a row that may fail to read before a refresh stops reading and moves on
LOG_READS = 400  # job logs one refresh may read; the rest wait for the next refresh
LOG_SECONDS = 120  # and the seconds it may take, so a refresh stays under 5 minutes (#1441); the rest wait the same way
RESCAN = timedelta(hours=3)  # a job finishes after it was listed, so each refresh looks back this far
COST_KEEP = timedelta(days=9)


def read_cost_cache(path: str) -> dict:
    try:
        cache = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"scanned": "", "jobs": {}}
    return cache if isinstance(cache, dict) and isinstance(cache.get("jobs"), dict) else {"scanned": "", "jobs": {}}


def job_cost(log: str) -> tuple[int, str] | None:
    """(cents, role) from the line the role action prints, or None for a job that ran no Claude."""
    found = COST_LOG.findall(log)
    return (sum(int(float(usd) * 100 + 0.5) for _, usd in found), found[0][0]) if found else None


def job_saved(log: str) -> dict[str, list[int]]:
    """{kind: [local jobs, Claude tokens saved]} from the local brain lines in a job log."""
    out: dict[str, list[int]] = {}
    for kind, ran, tokens in SAVED_LOG.findall(log):
        row = out.setdefault(kind, [0, 0])
        row[0] += ran != "claude"  # "rules" and "local" both ran without Claude
        row[1] += int(tokens)
    return out


def local_savings(cache_path: str) -> dict[str, dict[str, int]]:
    """The local brain's jobs and the Claude tokens they saved (estimates) over the cost cache's days, by kind."""
    out: dict[str, dict[str, int]] = {}
    for job in read_cost_cache(cache_path)["jobs"].values():
        for kind, (runs, tokens) in (job.get("saved") or {}).items():
            row = out.setdefault(kind, {"runs": 0, "saved_tokens": 0})
            row["runs"] += int(runs)
            row["saved_tokens"] += int(tokens)
    return out


def log_costs(repo: str, cache_path: str, now: datetime, known_runs: set[str], db_path: str | None = None,
              clock: Callable[[], float] = time.monotonic) -> list[dict]:
    """Cost records from the role jobs' logs (#1255): Gitea's artifact service has timed out on every upload since
    30 Oct, so the artifacts stopped. Each record looks like an office-cost artifact, so the sums need no change.
    Only new logs are read: `cache_path` keeps the answer for each job, outside the published site. The job count
    comes from Gitea's database when `db_path` can be read, and the scan stops after LOG_SECONDS (#1441)."""
    cache = read_cost_cache(cache_path)
    jobs = cache["jobs"]
    since = (when(cache.get("scanned")) or now - COST_KEEP) - RESCAN
    reads, fails, finished = 0, 0, True
    deadline = clock() + LOG_SECONDS
    total = job_total(db_path, repo)
    if total is None:
        try:
            total = dash().gitea_get(f"repos/{repo}/actions/jobs?limit=1").get("total_count", 0)
        except (OSError, ValueError) as err:  # a slow count must not lose the whole refresh either
            dash().WARNINGS.append(f"Cost scan skipped: job count not read ({type(err).__name__}).")
            total, finished = 0, False
    # Gitea lists jobs oldest first, so walk back from the last page.
    for page in range(-(-total // 50), 0, -1):
        if clock() >= deadline:
            finished = False
            break
        try:
            items = dash().gitea_get(f"repos/{repo}/actions/jobs?limit=50&page={page}").get("jobs") or []
        except (OSError, ValueError) as err:  # a slow or cut-off page must not lose the whole refresh
            dash().WARNINGS.append(f"Cost scan stopped early: job list page {page} not read ({type(err).__name__}).")
            finished = False
            break
        done = [j for j in items if when(j.get("completed_at"))]
        for job in sorted(done, key=lambda j: -j["id"]):
            key = str(job["id"])
            if key in jobs or not role_of(job.get("name", "")):
                continue
            if reads >= LOG_READS or clock() >= deadline:
                finished = False
                break
            reads += 1
            try:
                text = dash().gitea_job_log(repo, job["id"])
                # Only the revise round's fix job runs the triage, so a PR's test output can't add a fake line.
                fix = job.get("name", "").rsplit("/", 1)[-1].strip().split(" (")[0] == "fix"
                found, saved = job_cost(text), job_saved(text) if fix else {}
                fails = 0
            except urllib.error.HTTPError as err:
                if err.code not in (404, 410):  # a server hiccup: try this log again next time
                    fails += 1
                    print(f"cost log of job {key} not read (HTTP {err.code}); tried again while inside RESCAN",
                          file=sys.stderr)
                    if fails >= LOG_FAILS:
                        break
                    continue
                found, saved = None, {}  # the log has gone: nothing to read next time either
                fails = 0
            except OSError as err:  # a slow log: it gets another try while it's inside RESCAN, then it's dropped
                fails += 1
                print(f"cost log of job {key} not read ({type(err).__name__}); tried again while inside RESCAN",
                      file=sys.stderr)
                if fails >= LOG_FAILS:
                    break
                continue
            jobs[key] = {"at": job["completed_at"], "run": job.get("run_id"), "cents": found[0] if found else None,
                         "role": found[1] if found else "", **({"saved": saved} if saved else {})}
        if fails >= LOG_FAILS or not finished or (done and max(when(j["completed_at"]) for j in done) < since):
            break
    if not finished and clock() >= deadline:
        print(f"cost scan stopped at its {LOG_SECONDS} s budget after {reads} logs; the rest wait for the next refresh",
              file=sys.stderr)
    oldest = now - COST_KEEP
    cache["jobs"] = {k: v for k, v in jobs.items() if (when(v.get("at")) or now) >= oldest}
    if finished:
        cache["scanned"] = now.isoformat()
    Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
    write_atomic(cache_path, json.dumps(cache, separators=(",", ":")))
    return [{"name": f"office-cost-{v['cents']}c-{v['run']}-1-{v['role']}-{int(k) % 0x1000000:06x}",
             "created_at": v["at"]}
            for k, v in cache["jobs"].items() if v.get("cents") is not None and str(v.get("run")) not in known_runs]
