"""Busy and idle time of the office's developers and reviewers, for the COO's daily report (#624).

Reads the jobs of every workflow run in the last --hours hours and prints a short Markdown
table: per group, the hours of work done, the share of the window with at least one at work,
how many worked at once at most, and the longest stretch with none at work. Developers sitting
idle while tickets wait is an incident (docs/office-runbook.md), so this shows when it happened.
A plain script, no AI, so it costs nothing.

    python scripts/office_capacity.py --hours 24
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

# Job names in the office workflows (a reusable workflow's jobs show as "review / code-reviewer").
GROUPS = {
    "Developers": ("developer", "fix", "resolve"),
    "Reviewers": ("code-reviewer", "security-reviewer", "qa-tester", "approver", "recheck"),
    "Planning": ("product-manager", "solution-architect", "designer"),
}


def group_of(job_name: str) -> str:
    """The group of a job by the last part of its name, or "" for plumbing jobs (find, scope, CI)."""
    last = job_name.rsplit("/", 1)[-1].strip().split(" (")[0]
    return next((g for g, names in GROUPS.items() if last in names), "")


def when(stamp: str | None) -> datetime | None:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None


def spans(jobs: list[dict], start: datetime, end: datetime) -> dict[str, list[tuple[datetime, datetime]]]:
    """Each group's job time spans, cut to the window. Jobs still running count up to the end."""
    out: dict[str, list[tuple[datetime, datetime]]] = {g: [] for g in GROUPS}
    for job in jobs:
        group = group_of(job.get("name", ""))
        began = when(job.get("started_at"))
        if not group or not began or job.get("conclusion") == "skipped":
            continue
        done = when(job.get("completed_at")) or end
        a, b = max(began, start), min(done, end)
        if b > a:
            out[group].append((a, b))
    return out


def summary(group_spans: list[tuple[datetime, datetime]], start: datetime, end: datetime) -> dict:
    """Busy hours, covered share, most at once and the longest idle stretch for one group."""
    busy = sum((b - a for a, b in group_spans), timedelta(0))
    events = sorted([(a, 1) for a, _ in group_spans] + [(b, -1) for _, b in group_spans])
    covered, longest, most, running = timedelta(0), timedelta(0), 0, 0
    last = start
    for t, step in events:
        if running > 0:
            covered += t - last
        else:
            longest = max(longest, t - last)
        running += step
        most = max(most, running)
        last = t
    if running == 0:
        longest = max(longest, end - last)
    window = end - start
    return {"busy_h": busy.total_seconds() / 3600, "covered": covered / window if window else 0.0,
            "most": most, "longest_idle_h": longest.total_seconds() / 3600}


def table(jobs: list[dict], now: datetime, hours: float) -> str:
    start = now - timedelta(hours=hours)
    lines = [f"Busy vs idle, last {hours:g} hours (from job times; quiet hours count as idle):", "",
             "| Group | Hours of work | Time with at least one at work | Most at once | Longest with none |",
             "| --- | --- | --- | --- | --- |"]
    for group, group_spans in spans(jobs, start, now).items():
        s = summary(group_spans, start, now)
        lines.append(f"| {group} | {s['busy_h']:.1f} h | {s['covered']:.0%} | {s['most']} "
                     f"| {s['longest_idle_h']:.1f} h |")
    return "\n".join(lines)


def gh_json(*args: str):
    return json.loads(subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout or "null")


def read_jobs(repo: str, since: datetime) -> list[dict]:
    runs = gh_json("run", "list", "-R", repo, "--created", f">={since:%Y-%m-%dT%H:%M:%SZ}", "--limit", "500",
                   "--json", "databaseId,conclusion") or []
    jobs: list[dict] = []
    for run in runs:
        if run.get("conclusion") == "skipped":
            continue
        found = gh_json("api", f"repos/{repo}/actions/runs/{run['databaseId']}/jobs?per_page=100") or {}
        jobs += found.get("jobs", [])
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--hours", type=float, default=24)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    try:
        jobs = read_jobs(os.environ["GITHUB_REPOSITORY"], now - timedelta(hours=args.hours))
    except (subprocess.CalledProcessError, ValueError, KeyError) as err:
        print(f"Could not read the jobs, so no busy vs idle table: {err}", file=sys.stderr)
        return 1
    print(table(jobs, now, args.hours))
    return 0


if __name__ == "__main__":
    sys.exit(main())
