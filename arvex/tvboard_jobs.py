"""The TV board's job rows and the side screen's copy under `/health` (#84). Moved out of `tvboard.py` (#1730)
as a base class of `TvBoard`, which sets every attribute used here."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .jobs import RUNNING, Job
from .tvboard_text import HOLD_SECONDS, MAX_JOB_ROWS, MAX_JOBS_KEPT, MAX_TITLE, JobRow, Target, tv_safe

log = logging.getLogger("arvex.tvboard")  # the name its lines had before the split


class TvJobs:
    """`TvBoard`'s job rows, its task tracking and the side screen's copy."""

    # --- jobs --------------------------------------------------------------
    def job_changed(self, job: Job) -> None:
        """JobManager's on_change hook: runs on the event loop, so the broadcast is scheduled, not awaited."""
        now = self._clock()
        until = None if job.status == RUNNING else now + HOLD_SECONDS
        title = tv_safe(job.label)[:MAX_TITLE] or "task"
        self._jobs[job.id] = JobRow(job.id, title, job.status, until)
        self._prune_jobs()
        running = sum(1 for r in self._jobs.values() if r.status == RUNNING)
        # The PC strip follows these too, so they always go to the main face.
        message = {"type": "job", "id": job.id, "title": title, "status": job.status, "running": running}
        self._track(self._job_update(message), "arvex-tv-job")

    async def _job_update(self, message: dict) -> None:
        try:
            await self._hub.broadcast(message)
        except Exception as exc:  # noqa: BLE001 - the side screen's copy is still updated
            log.warning("A job update for the face failed: %s", type(exc).__name__)
        await self._sync()  # the TV can be plugged in or renumbered between jobs; the 30 s cache applies

    def _track(self, coro: Any, name: str) -> None:
        task = asyncio.get_running_loop().create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)

    def _prune_jobs(self) -> None:
        now = self._clock()
        for row in [r for r in self._jobs.values() if r.until is not None and r.until <= now]:
            del self._jobs[row.id]
        done = sorted((r for r in self._jobs.values() if r.until is not None), key=lambda r: r.until or 0)
        for row in done[:max(0, len(self._jobs) - MAX_JOBS_KEPT)]:
            del self._jobs[row.id]

    def _task_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("A TV update failed: %s", type(task.exception()).__name__)

    # --- the side screen's copy ---------------------------------------------
    def _publish(self, target: Target | None) -> None:
        """Keep `/health` → `tv` in step, for a side screen that is the TV; None when it isn't."""
        if target != "side":
            self._hub.tv = None
            return
        self._prune()
        self._prune_jobs()
        private = self.private()
        self._v += 1
        rows = list(self._jobs.values())
        shown = [r for r in rows if r.status == RUNNING][::-1] + [r for r in rows if r.status != RUNNING][::-1]
        last = self._last
        self._hub.tv = {
            "screen": self._tv, "v": self._v,
            "alerts": [c.message(private, len(self._cards)) for c in self._cards],
            "last": None if last is None else ({"at": int(last.at)} if private
                                               else {"title": last.title, "at": int(last.at)}),
            "jobs": [{"id": r.id, "title": r.title, "status": r.status, "until": None if r.until is None
                      else int(r.until)} for r in shown[:MAX_JOB_ROWS]],
            "running": sum(1 for r in rows if r.status == RUNNING),
        }
