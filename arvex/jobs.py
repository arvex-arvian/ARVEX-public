"""Background jobs: long tasks that run while ARVEX keeps talking.

A job is either a command (a list of arguments, never a shell string) or an async
callable. Starting one returns an id at once; the work runs on the event loop
without blocking it.

Jobs live in memory only. They survive a face reload (the face is just a client)
but not a restart of ARVEX. This module only runs what it is handed: deciding what
may run belongs to the callers.

The job and its limits live in `jobs_model.py`, running one in `jobs_running.py` and stopping its process in
`jobs_process.py` (#1731); every name is imported back here.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence

from .jobs_model import (  # noqa: F401
    CANCELLED,
    FAILED,
    FINISHED,
    KILL_GRACE_SECONDS,
    LINE_CHARS,
    MAX_JOBS,
    MAX_LABEL_CHARS,
    RUNNING,
    TAIL_LINES,
    TIMED_OUT,
    Job,
    TooManyJobs,
)
from .jobs_process import _signal, _signal_tree, _stop_process  # noqa: F401
from .jobs_running import JobRunning
from .pause import ToolPause

log = logging.getLogger(__name__)


class JobManager(JobRunning):
    def __init__(self, max_jobs: int = MAX_JOBS, pause: ToolPause | None = None,
                 on_change: Callable[[Job], None] | None = None) -> None:
        self.max_jobs = max_jobs
        self.pause = pause
        self.on_change = on_change  # called on the event loop when a job starts and when it ends (#84)
        self._jobs: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # --- starting -------------------------------------------------------
    def start_command(self, label: str, args: Sequence[str], cwd: str | None = None,
                      timeout: float | None = None, env: dict[str, str] | None = None,
                      on_output: Callable[[str], None] | None = None) -> str:
        """Run a command in the background and return its job id. Needs a running event loop.

        `cwd` is the folder it runs in. `env` replaces the environment it inherits (None = ARVEX's own).
        After `timeout` seconds the process (and its children) is
        stopped and the job ends as "timed out". `on_output`, if given, gets each piece of output as it
        arrives, uncut, for a caller that must read more than the kept tail.
        """
        argv = [str(a) for a in args]
        if not argv:
            raise ValueError("A command needs at least one argument.")
        return self._start(label, lambda job: self._run_command(job, argv, cwd, timeout, env, on_output))

    def start_task(self, label: str, func: Callable[[], Awaitable[object]]) -> str:
        """Run an async callable in the background and return its job id."""
        return self._start(label, lambda job: self._run_callable(job, func))

    def _start(self, label: str, runner: Callable[[Job], Awaitable[None]]) -> str:
        if self.pause is not None:
            self.pause.check()  # raises ToolsPaused while the kill switch is on
        self._make_room()
        job = Job(uuid.uuid4().hex[:8], label.strip()[:MAX_LABEL_CHARS] or "task", time.time())
        self._jobs[job.id] = job
        self._tasks[job.id] = asyncio.create_task(runner(job), name="arvex-job-" + job.id)
        self._changed(job)
        return job.id

    def _changed(self, job: Job) -> None:
        if self.on_change is None:
            return
        try:
            self.on_change(job)
        except Exception:  # a broken listener never breaks a job
            log.warning("A job listener failed", exc_info=True)

    def _make_room(self) -> None:
        while len(self._jobs) >= self.max_jobs:
            done = [j for j in self._jobs.values() if j.status != RUNNING]
            if not done:
                raise TooManyJobs("Too many jobs are running at once.")
            oldest = min(done, key=lambda j: j.finished_at or j.started_at)
            del self._jobs[oldest.id]
            self._tasks.pop(oldest.id, None)

    # --- cancelling -----------------------------------------------------
    async def cancel(self, job_id: str) -> bool:
        """Stop a running job. True if it was running; an unknown or finished job is left alone."""
        job = self._jobs.get(job_id)
        task = self._tasks.get(job_id)
        if job is None or task is None or job.status != RUNNING:
            return False
        task.cancel()
        await asyncio.wait({task})
        if job.status == RUNNING:  # cancelled before it ever got to run
            self._finish(job, CANCELLED)
        return True

    async def cancel_all(self) -> int:
        """Cancel every running job and return how many there were."""
        running = self.running()
        for job in running:
            await self.cancel(job.id)
        return len(running)

    async def close(self) -> None:
        """Cancel everything still running, so no process outlives ARVEX."""
        for job in self.running():
            await self.cancel(job.id)

    # --- looking --------------------------------------------------------
    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def running(self) -> list[Job]:
        return [j for j in self.list() if j.status == RUNNING]

    def list(self) -> list[Job]:
        """Running jobs first, then the rest with the newest finished at the front."""
        # Newest started first before the stable sorts, so jobs with the same
        # timestamp (Windows' clock ticks about every 15 ms) keep newest first.
        jobs = list(reversed(self._jobs.values()))
        running = [j for j in jobs if j.status == RUNNING]
        done = [j for j in jobs if j.status != RUNNING]
        running.sort(key=lambda j: j.started_at, reverse=True)
        done.sort(key=lambda j: j.finished_at or j.started_at, reverse=True)
        return running + done

    # --- voice ----------------------------------------------------------
    def _matching(self, target: str) -> list[Job]:
        """Running jobs a spoken target means; every running job when the target is empty."""
        running = self.running()
        if not target:
            return running
        words = set(re.findall(r"\w+", target.lower()))
        return [j for j in running if words & set(re.findall(r"\w+", j.label.lower()))]

    def is_cancel_request(self, target: str) -> bool:
        """Whether "cancel <target>" is about a job (so "cancel my meeting" can go to Claude)."""
        return not target or bool(self._matching(target))

    async def cancel_by_name(self, target: str) -> str:
        """Cancel the running job a spoken request means, and say what happened.

        An empty target means the newest running job ("cancel that").
        """
        if not self.running():
            return "There's nothing running to cancel."
        running = self._matching(target)
        if not running:
            return "I'm not running anything like that."
        job = running[0]
        await self.cancel(job.id)
        return "Cancelled the " + job.label + "."


_NUMBERS = ["No", "One", "Two", "Three", "Four", "Five"]
_SPOKEN = {RUNNING: "is running", FINISHED: "finished", FAILED: "failed", CANCELLED: "was cancelled",
           TIMED_OUT: "timed out"}
MAX_SPOKEN_JOBS = 5


def spoken_summary(jobs: Sequence[Job]) -> str:
    """A short answer to "what are you working on?": plain words, no ids or raw output."""
    if not jobs:
        return "I'm not working on anything right now."
    shown = list(jobs[:MAX_SPOKEN_JOBS])
    parts = ["the " + j.label + " " + _SPOKEN[j.status] for j in shown]
    noun = "thing" if len(shown) == 1 else "things"
    text = _NUMBERS[len(shown)] + " " + noun + ": " + ", ".join(parts) + "."
    if len(jobs) > len(shown):
        text += " And " + str(len(jobs) - len(shown)) + " more."
    return text
