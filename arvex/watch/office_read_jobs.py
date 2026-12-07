"""The job and runner parsers, and the two job lists the office reads (#1634)."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from .office_checks import QUEUED_JOBS, WATCHED_RUNNERS, JobFacts, RunnerFacts
from .office_read_base import PAGE, ReadOnlyGitea, _dicts, _labels_of, _number, _time

_JOB_NAME = re.compile(r"[a-z][a-z0-9_-]{0,29}")
QUEUED = "queued"  # Gitea's API word for a job waiting for a runner; its "waiting" is a job held by its `needs`


def _job_name(value: Any) -> str:
    """A job's name only when it is a short plain word (scope, start-ci); anything else stays out of the alarm."""
    return value if isinstance(value, str) and _JOB_NAME.fullmatch(value) else ""


def parse_jobs(answer: Any) -> tuple[JobFacts, ...] | None:
    tasks = _dicts(answer, "workflow_runs")
    if tasks is None:
        return None
    return tuple(JobFacts(t["status"], created, _time(t.get("updated_at")), _job_name(t.get("name")))
                 for t in tasks
                 if isinstance(t.get("status"), str) and (created := _time(t.get("created_at"))) is not None)


def _never_started(job: dict) -> bool:
    """Gitea counts a job's attempts as runners take it, so 0 means this wait began when the job was made. A re-run
    job waits again from a time the API doesn't give."""
    attempt = job.get("run_attempt")
    return isinstance(attempt, int) and not isinstance(attempt, bool) and attempt == 0


def parse_queued_jobs(answer: Any) -> tuple[tuple[JobFacts, ...], int] | None:
    """The jobs waiting for a runner, from /actions/jobs?status=queued (#1334), and how many more Gitea counts than
    it listed (`total_count`, labels not known). /actions/tasks can't say this: Gitea makes a task only once a runner
    takes the job. A job of any other status means the filter wasn't applied: None, never a short queue."""
    jobs = _dicts(answer, "jobs")
    if not isinstance(answer, dict) or jobs is None or any(j.get("status") != QUEUED for j in jobs):
        return None
    facts = tuple(JobFacts("waiting", created, created if _never_started(j) else None, _job_name(j.get("name")),
                           _labels_of(j.get("labels")))
                  for j in jobs if (created := _time(j.get("created_at"))) is not None)
    total = answer.get("total_count")
    counted = total if isinstance(total, int) and not isinstance(total, bool) and total > len(jobs) else len(jobs)
    return facts, counted - len(facts)


def parse_job_lists(answer: Any) -> tuple[tuple[JobFacts, ...], int | None] | None:
    """The started jobs (tasks) and the queued ones, from `_job_lists`, and `queued_more`. None if the tasks can't
    be read. When only the queued list can't, the started jobs are kept and `queued_more` is None: the queue is
    UNKNOWN, never 0. The queued list is the one count of waiting jobs, so a task never adds to it."""
    tasks_answer, queued_answer = answer
    tasks = parse_jobs(tasks_answer)
    if tasks is None:
        return None
    started = tuple(j for j in tasks if j.status not in QUEUED_JOBS)
    queued = parse_queued_jobs(queued_answer)
    return (started, None) if queued is None else (started + queued[0], queued[1])


def parse_runners(answer: Any) -> tuple[RunnerFacts, ...] | None:
    """The test runners (WATCHED_RUNNERS) only, by id. None of them listed means offline can't be told: the
    runners are registered above this repo, so Gitea lists none or only others."""
    runners = _dicts(answer, "runners")
    if runners is None:
        return None
    watched = tuple(RunnerFacts(r["id"], r.get("status") != "offline") for r in runners
                    if _number(r.get("id")) and isinstance(r.get("name"), str) and r["name"] in WATCHED_RUNNERS)
    return watched or None


async def _job_lists(reader: ReadOnlyGitea) -> tuple[Any, Any]:
    """The newest tasks (jobs a runner took), and the queued jobs or the Exception that call raised. A failed task
    list fails the whole jobs part; a failed queued list only makes the queue UNKNOWN (`parse_job_lists`)."""
    tasks, queued = await asyncio.gather(reader.get("/actions/tasks", {"limit": PAGE}),
                                         reader.get("/actions/jobs", {"status": QUEUED, "limit": PAGE}),
                                         return_exceptions=True)
    for answer in (tasks, queued):
        if isinstance(answer, BaseException) and not isinstance(answer, Exception):
            raise answer  # a cancel is never swallowed
    if isinstance(tasks, Exception):
        raise tasks
    return tasks, queued
