"""Build the data file for the live office dashboard (dashboard/index.html).

Reads the board from GitHub (tickets, PRs, workflow runs and their jobs, the office-cost artifacts) and writes one
JSON file the page draws from: who is working on which ticket, each ticket's stage and ETA, the review queue, merges,
failures and the Claude spend against the office budget. A plain script, no AI, so it costs nothing. The
office-dashboard workflow runs it every 10 minutes and publishes the page to GitHub Pages.

    python scripts/office_dashboard.py --out site/data.json

The logic lives in scripts/office_dashboard_<part>.py, one module per part (#1711). This file is the entry point:
main(), refresh(), Stages and WARNINGS, and a re-export of every name that used to live here, so old imports keep
working. Tests patch gitea_get, gitea_job_log, gh_pages and WARNINGS on this module, so the moved code looks those
up here when it runs (office_dashboard_base.dash()).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error  # noqa: F401  (tests reach urllib.request through this module)
import urllib.request  # noqa: F401
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from scripts import hq_jobs  # noqa: F401  (tests patch hq_jobs.GITEA_DB through this module)
except ImportError:  # run as a script: scripts/ is on the path
    import hq_jobs  # noqa: F401
# isort: off
from office_dashboard_base import (  # noqa: E402, F401
    _CLOSES, _COST, _DATE, _ETA, _HASH, _JOB_PR, _SPAN, AGENTS, BUILDING, CHECKING, LIVE, MELBOURNE, OFFICE_RUN,
    ROLE_NAMES, dash, day_label, day_start, group_of, hour_label, mel, nice, parse_eta, role_of, week_start, when,
    write_atomic)
from office_dashboard_spend import PLAN_FRESH, PLAN_READING, QUEUE_STATUS, plan_from_file, plan_used, queue_line, spend  # noqa: E402, F401
from office_dashboard_board import (  # noqa: E402, F401
    closed_recent, linked, open_prs, pr_state, stage_of, tickets, working_now)
from office_dashboard_charts import (  # noqa: E402, F401
    EARNING_EPICS, EARNING_TRACKS, earning_tracks, epics, failures, jobs_by_hour, per_day)
from office_dashboard_build import MAX_SLOW_ROWS, REVIEW_WAIT_HOURS, SLOW_RUN_MINUTES, build, slowdowns  # noqa: E402, F401
from office_dashboard_history import (  # noqa: E402, F401
    FRESH, HISTORY_DAYS, SLOT, events, iso, merge_history, read_history, safe_when, slot_key, snapshot)
from office_dashboard_gitea import (  # noqa: E402, F401
    _IN_REPO, closed_earning, db_rows, earning_tickets, gitea_db_path, job_counts, job_total, runner_counts)
from office_dashboard_costs import (  # noqa: E402, F401
    COST_KEEP, COST_LOG, LOG_FAILS, LOG_READS, LOG_SECONDS, RESCAN, job_cost, job_saved, local_savings, log_costs,
    read_cost_cache)
from office_dashboard_api import (  # noqa: E402, F401
    MAX_PAGES, gh_pages, gitea_get, gitea_job_log, like_github, workflow_names)
# isort: on

# The office's pace on GitHub before the account was suspended, to compare the Gitea office against.
GITHUB_BASELINE = {"when": "27 Oct, 10am to 12:40am", "prs_merged": 84, "tickets_done": 78,
                   "tickets_per_day": 100, "per_day_when": "around 28 Oct"}

WARNINGS: list[str] = []  # shown on the page, so a cut-short number never passes as complete


class Stages:
    """How long each part of one refresh took (#1441). A refresh slower than the task's 10 minutes makes Windows skip
    the next start, so HQ's data went 27 minutes stale; the printed line shows which part was slow."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.started = clock()
        self.took: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        began = self.clock()
        try:
            yield
        finally:
            self.took[name] = self.took.get(name, 0.0) + self.clock() - began

    def line(self) -> str:
        parts = "".join(f"{name} {seconds:.1f}s, " for name, seconds in self.took.items())
        return f"Timings: {parts}total {self.clock() - self.started:.1f}s"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="site/data.json")
    parser.add_argument("--history-in", help="the history.json the live page has now (missing = start fresh)")
    parser.add_argument("--history-out", help="where to write the history with this run added")
    parser.add_argument("--gitea-db", help="on Gitea: its database file, read only, for the runner and job counts and "
                                           "the counts it can answer faster than the API "
                                           "(default: ARVEX_GITEA_DB, else HQ's JOBS path)")
    parser.add_argument("--cost-cache", help="on Gitea: where to keep what the role jobs' logs say they cost")
    args = parser.parse_args()
    stages = Stages()
    try:
        refresh(args, stages)
    finally:
        print(stages.line())  # also when the refresh fails, so the task's log shows which part was slow (#1441)


def refresh(args: argparse.Namespace, stages: Stages) -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    now = datetime.now(timezone.utc)
    db = gitea_db_path(args.gitea_db)
    db_file = str(db) if db else None
    week_ago = now - timedelta(days=8)  # keep this wider than closed_recent's 7 days, or Done loses its oldest day
    since = (now - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    older = lambda field: lambda item: (when(item.get(field)) or now) < week_ago  # noqa: E731

    with stages.stage("open lists"):
        issues = gh_pages(f"repos/{repo}/issues?state=open")
        prs = gh_pages(f"repos/{repo}/pulls?state=open")
    with stages.stage("closed lists"):
        closed_prs = gh_pages(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc",
                              stop=older("updated_at"))
        closed_issues = gh_pages(f"repos/{repo}/issues?state=closed&since={since}")
    day = (now - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    gitea = bool(os.environ.get("GITEA_URL"))
    with stages.stage("runs"):
        # The office starts about a thousand runs a day, past what one listing returns, so ask
        # only for the live ones and the failed ones.
        # Gitea answers waiting, pending and requested with the same runs, so each run is kept once.
        runs = list({r["id"]: r for status in LIVE
                     for r in gh_pages(f"repos/{repo}/actions/runs?status={status}", "workflow_runs")}.values())
        # Gitea knows only "failure" of these and ignores `created`, so it stops at runs older than a day.
        failed = [r for status in (("failure",) if gitea else ("failure", "timed_out", "startup_failure"))
                  for r in gh_pages(f"repos/{repo}/actions/runs?status={status}&created=%3E%3D{day}",
                                    "workflow_runs", stop=older("created_at") if gitea else None)
                  if not gitea or (when(r.get("created_at")) or now) >= now - timedelta(hours=25)]
        failed.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    with stages.stage("jobs"):
        # Jobs only for the office's own live runs (the rest are robot steps), at most 40 runs, to
        # stay well inside the hourly API allowance the office's token shares.
        office = [r for r in runs if r["status"] in LIVE and OFFICE_RUN.match(r.get("name") or "")]
        jobs = {r["id"]: gh_pages(f"repos/{repo}/actions/runs/{r['id']}/jobs", "jobs") for r in office[:40]}
    with stages.stage("artifacts"):
        artifacts = gh_pages(f"repos/{repo}/actions/artifacts", "artifacts", stop=older("created_at"))
    if gitea and args.cost_cache:
        with stages.stage("cost logs"):
            saved = {m.group(1) for a in artifacts
                     if (m := re.match(r"office-cost-\d+c-(\d+)-", a.get("name", "")))}
            artifacts += log_costs(repo, args.cost_cache, now, saved, db_file)
    with stages.stage("releases"):
        releases = gh_pages(f"repos/{repo}/releases", stop=older("published_at")) if args.history_out else []
    with stages.stage("earning"):
        # Gitea has no sub-issue counts, so the earning tracks count every closed earning ticket, not just this week's.
        earning_closed = earning_tickets(repo, db_file) if gitea else None

    def number(name: str, default: float) -> float:
        try:
            return float(os.environ.get(name) or default)
        except ValueError:
            return default

    settings = {"repo": repo, "budget_week": number("OFFICE_BUDGET_WEEK_USD", 400),
                "budget_5h": number("OFFICE_BUDGET_5H_USD", 0), "stop_at": number("OFFICE_BUDGET_STOP", 0.85),
                "daily_cap": number("OFFICE_DAILY_CAP", 40), "max_open_prs": number("OFFICE_MAX_OPEN", 16),
                "autopilot": (os.environ.get("OFFICE_AUTOPILOT") or "").startswith("true"),
                "web": (os.environ.get("GITEA_WEB") or "https://github.com").rstrip("/")}
    data = build(issues=issues, prs=prs, closed_prs=closed_prs, closed_issues=closed_issues, runs=runs, failed=failed,
                 jobs=jobs, artifacts=artifacts, settings=settings, now=now, earning_closed=earning_closed)
    if args.history_out:
        costs = [t for a in artifacts if _COST.match(a.get("name", "")) and (t := when(a.get("created_at")))]
        covers = {"prs": week_ago, "tickets": week_ago, "jobs": min(costs, default=now),
                  "failed": now - timedelta(hours=25)}
        found = events(issues=issues, prs=prs, closed_prs=closed_prs, closed_issues=closed_issues, failed=failed,
                       artifacts=artifacts, releases=releases)
        history = merge_history(read_history(args.history_in), found, snapshot(data), now, covers)
        Path(args.history_out).parent.mkdir(parents=True, exist_ok=True)
        write_atomic(args.history_out, json.dumps(history, separators=(",", ":")))
        data["has_history"] = True  # tells the next run a missing history.json is a lost one, not the first
        print(f"Wrote {args.history_out}: {len(history['snapshots'])} snapshots")
    data["runners"] = runner_counts(str(db), now) if db else None
    data["job_counts"] = job_counts(db, now)
    # #2133: reads the cost cache that log_costs wrote earlier in this refresh, so it covers the same COST_KEEP days.
    kinds = local_savings(args.cost_cache) if gitea and args.cost_cache else {}
    data["local_brain"] = {"days": COST_KEEP.days, "kinds": kinds}
    if gitea:
        with stages.stage("milestones"):
            data["milestones"] = [{"title": m.get("title", ""), "open": m.get("open_issues", 0),
                                   "closed": m.get("closed_issues", 0),
                                   "due": mel(due).split(",")[0] if (due := when(m.get("due_on"))) else ""}
                                  for m in gh_pages(f"repos/{repo}/milestones?state=open")]
    data["spend"]["plan_used"] = plan_from_file(Path(args.out).with_name(PLAN_READING), now)
    data["queue"] = queue_line(Path(os.environ.get("ARVEX_QUEUE_STATUS") or QUEUE_STATUS), now)
    data["warnings"] = WARNINGS
    data["web"] = (os.environ.get("GITEA_WEB") or "https://github.com").rstrip("/")
    if os.environ.get("GITEA_URL"):
        data["baseline"] = GITHUB_BASELINE  # only worth comparing once the office has left GitHub
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    write_atomic(args.out, json.dumps(data, indent=1))
    print(f"Wrote {args.out}: {len(data['tickets'])} tickets, {len(data['working_now'])} at work, "
          f"${data['spend']['today']:.2f} spent today")


if __name__ == "__main__":
    main()
