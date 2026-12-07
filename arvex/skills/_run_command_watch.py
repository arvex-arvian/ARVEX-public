"""The run_command skill's jobs, the watcher that speaks the summary and close, as a mixin of `RunCommandSkill`.
Split from run_command.py (#1748)."""

from __future__ import annotations

import asyncio
import logging

from ..jobs import RUNNING, JobManager
from ._run_command_speech import summarise

log = logging.getLogger("arvex.skills.run_command")  # the name it logged under before the split (#1748)


class _WatchMixin:
    """`close`, `jobs`, `watch` and `_announce` of `RunCommandSkill`."""

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    def jobs(self) -> JobManager | None:
        return getattr(self.ctx.assistant, "jobs", None) if self.ctx is not None else None

    def watch(self, job_id: str, command: str, name: str) -> None:
        task = asyncio.create_task(self._announce(job_id, command, name), name="arvex-command-watch")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _announce(self, job_id: str, command: str, name: str) -> None:
        """Wait gently for the job, then say the summary once."""
        jobs = self.jobs()
        delay = 0.5
        while jobs is not None:
            job = jobs.get(job_id)
            if job is None:
                return
            if job.status != RUNNING:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, 5.0)
        else:
            return
        notifier = self.ctx.notifier if self.ctx is not None else None
        if notifier is None:
            return
        try:
            await notifier.notify(summarise(job, command, name, self.timeout))
        except Exception:
            log.warning("Could not announce a finished command", exc_info=True)
