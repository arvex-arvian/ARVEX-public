"""The office alarm's CI and review-desk reads (#1152): CI on main, the review desk's newest runs and
OFFICE_QUIET_HOURS, and which open PRs wait for a review (from the office's own read). GET only. A part that can't
be read is None, so its check is UNKNOWN.

Only times, flags and counts are kept: never a run's title, a job's log or a PR's title.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Final

from .alarm_checks_ci import REVIEWS_PAUSED_AFTER, MainCi, ReviewRun
from .gitea import GiteaError
from .office_read_base import APPROVED_LABEL, PAGE, ReadOnlyGitea, _dicts, _labels, _number, _quiet, _time
from .office_read_ci import MERGE_BASE

CI_WORKFLOW: Final = "ci.yml"
REVIEW_WORKFLOW: Final = "office-review-pr.yml"  # the review desk, one run per PR (office_health_rules too)
QUIET_VARIABLE: Final = "OFFICE_QUIET_HOURS"
NIGHTLY_RUNS: Final = 10  # main's newest scheduled runs: a red streak longer than this is still red
REVIEW_JOB_READS: Final = 20  # at most this many desk runs' jobs per alarm run
JOB_READS_AT_ONCE: Final = 5
SCOPE_JOB: Final = "scope"  # the desk's first job: it decides whether the review runs (paused, quiet, autopilot)
VERDICT_LABELS: Final = frozenset({APPROVED_LABEL, "changes-requested"})
RED: Final = frozenset({"failure", "timed_out", "startup_failure"})
# Since #2372 a push to main starts no CI run: CI on main is the scheduled full run every 12 hours. An old push run
# (or a manual one) on main is never read, so a stale result can't stand in for main.
NIGHTLY_EVENTS: Final = frozenset({"schedule"})


def _run_id(run: dict) -> int:
    return run["id"] if _number(run.get("id")) else 0


def parse_main_ci(answer: Any, events: frozenset[str] = NIGHTLY_EVENTS) -> MainCi | None:
    """CI on main from ci.yml's runs started by `events`: the newest finished run decides (by id, so a green re-run of
    a red run clears it), and a red streak counts from when its oldest red run finished. Cancelled and skipped runs
    are no result. None when no finished run on main is in the answer (Gitea ignored the branch filter, or CI never
    ran), or when a run newer than the last green one hasn't finished: a re-run keeps its id and has no conclusion
    while it runs, so a red run being re-run would else drop out and look green. A new push looks the same, so it
    waits too."""
    runs = sorted((r for r in _dicts(answer, "workflow_runs") or []
                   if r.get("head_branch") == MERGE_BASE and r.get("event") in events and _number(r.get("id"))
                   and (not r.get("conclusion") or r.get("conclusion") == "success" or r.get("conclusion") in RED)),
                  key=_run_id, reverse=True)
    if not any(r.get("conclusion") for r in runs):
        return None
    red_since: datetime | None = None
    for run in runs:
        if run.get("conclusion") == "success":
            break
        if not run.get("conclusion"):
            return None  # unfinished above the last green run: maybe the red run re-running
        when = _time(run.get("completed_at"))
        if when is None:
            return None  # a red run with no finish time: how long main has been red can't be told
        red_since = when
    return MainCi(red_since)


def parse_review_list(answer: Any) -> list[tuple[int, datetime, str]] | None:
    """The desk's runs, newest first: (id, start, conclusion, "" while it runs). Cancelled runs are left out: the
    concurrency queue cancels them, and they say nothing about a pause."""
    runs = _dicts(answer, "workflow_runs")
    if runs is None:
        return None
    found = [(r["id"], when, r.get("conclusion") or "") for r in runs
             if _number(r.get("id")) and r.get("conclusion") != "cancelled" and (when := _time(r.get("created_at")))]
    return sorted(found, key=lambda f: f[0], reverse=True)


def parse_reviewed(answer: Any) -> bool | None:
    """Whether a desk run reviewed, from its jobs: False when every job was skipped, or the scope job finished and
    skipped every other job (paused, quiet hours, autopilot off). True once scope let any other job go. None while
    scope hasn't finished, when it failed, or when the jobs can't be read."""
    jobs = _dicts(answer, "jobs")
    if not jobs:
        return None
    if all(j.get("conclusion") == "skipped" for j in jobs):
        return False
    if not any(j.get("name") == SCOPE_JOB and j.get("conclusion") == "success" for j in jobs):
        return None
    others = [j for j in jobs if j.get("name") != SCOPE_JOB]
    if not others:
        return None
    return not all(j.get("conclusion") == "skipped" for j in others)


def parse_prs_waiting(answer: Any) -> int | None:
    """Open, ready PRs with no verdict label yet: the ones the desk should be reviewing. A PR from a fork is left
    out: the desk never reviews one (its scope job)."""
    prs = _dicts(answer)
    if prs is None:
        return None
    return sum(1 for p in prs if p.get("draft") is not True and not _labels(p) & VERDICT_LABELS and not _fork(p))


def _repo(pr: dict, side: str) -> Any:
    part = pr.get(side)
    repo = part.get("repo") if isinstance(part, dict) else None
    return repo.get("full_name") if isinstance(repo, dict) else None


def _fork(pr: dict) -> bool:
    """Whether the PR's branch is in another repository (or a deleted one). False when Gitea doesn't name the base."""
    base = _repo(pr, "base")
    return isinstance(base, str) and _repo(pr, "head") != base


def parse_scope_done(answer: Any) -> datetime | None:
    """When the desk run's scope job finished: it decided then, so quiet hours are judged by it too."""
    return next((_time(j.get("completed_at")) for j in _dicts(answer, "jobs") or [] if j.get("name") == SCOPE_JOB),
                None)


async def _judge(reader: ReadOnlyGitea, run_id: int, started: datetime, conclusion: str) -> ReviewRun | None:
    """One desk run from its jobs. None while it is in flight and its scope hasn't decided: it says nothing yet. A
    jobs read that failed leaves it unjudged, in flight or not."""
    if conclusion == "skipped":
        return ReviewRun(started, False)
    answer = await _quiet(reader.get(f"/actions/runs/{run_id}/jobs", {"limit": PAGE}))
    reviewed = parse_reviewed(answer)
    if reviewed is None and not conclusion and answer is not None:
        return None
    return ReviewRun(started, reviewed, parse_scope_done(answer))


async def read_review_runs(reader: ReadOnlyGitea, now: datetime) -> tuple[ReviewRun, ...] | None:
    """The desk's newest runs, newest first, read a few at a time until one reviewed or couldn't be judged, one
    started REVIEWS_PAUSED_AFTER ago, or REVIEW_JOB_READS runs were read. A run still waiting for its scope job is
    left out: in flight, it says nothing yet. When the reads stop at REVIEW_JOB_READS short of an hour with no review
    and older runs left unread, an unjudged run ends the list, so the check is UNKNOWN, not "all fine"."""
    listed = parse_review_list(await _quiet(reader.get(f"/actions/workflows/{REVIEW_WORKFLOW}/runs",
                                                       {"limit": PAGE})))
    if listed is None:
        return None
    found: list[ReviewRun] = []
    for start in range(0, min(len(listed), REVIEW_JOB_READS), JOB_READS_AT_ONCE):
        batch = listed[start:min(start + JOB_READS_AT_ONCE, REVIEW_JOB_READS)]
        judged = await asyncio.gather(*(_judge(reader, run_id, when, conclusion) for run_id, when, conclusion in batch))
        found += [run for run in judged if run is not None]
        if any(r.reviewed is not False for r in found) or (found and now - found[-1].started >= REVIEWS_PAUSED_AFTER):
            return tuple(found)
    if len(listed) > REVIEW_JOB_READS:
        found.append(ReviewRun(listed[REVIEW_JOB_READS][1], None))  # older runs unread: the streak can't be timed
    return tuple(found)


async def _quiet_setting(reader: ReadOnlyGitea) -> str | None:
    """OFFICE_QUIET_HOURS, "" when it isn't set (Gitea's 404), None when it can't be read."""
    try:
        answer = await reader.get(f"/actions/variables/{QUIET_VARIABLE}")
    except GiteaError as err:
        return "" if err.status == 404 else None
    value = answer.get("data") if isinstance(answer, dict) else None
    return value.strip() if isinstance(value, str) else None


async def read_alarm_ci(reader: ReadOnlyGitea, now: datetime) -> dict[str, Any]:
    """The AlarmSnapshot fields of `alarm_checks_ci`, read at once. `prs_waiting` is parsed from the office's own
    read of the open PRs (read_alarm), not read twice."""
    ci = f"/actions/workflows/{CI_WORKFLOW}/runs"
    nightly, runs, quiet = await asyncio.gather(
        _quiet(reader.get(ci, {"branch": MERGE_BASE, "event": "schedule", "limit": NIGHTLY_RUNS})),
        read_review_runs(reader, now), _quiet_setting(reader))
    return {"main_ci": parse_main_ci(nightly), "review_runs": runs, "quiet_setting": quiet}
