"""Running a job to its end: a callable or a command and its output, split out of `arvex/jobs.py` (#1731).

`JobManager` gets these methods from `JobRunning`, and its `_changed` tells listeners when a job ends.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable

from .jobs_model import CANCELLED, FAILED, FINISHED, LINE_CHARS, TIMED_OUT, Job
from .jobs_process import _stop_process

log = logging.getLogger("arvex.jobs")  # the same logger name as before the split


class JobRunning:
    """How `JobManager` runs a job and records how it ended."""

    _changed: Callable[[Job], None]

    # --- running --------------------------------------------------------
    async def _run_callable(self, job: Job, func: Callable[[], Awaitable[object]]) -> None:
        try:
            await func()
        except asyncio.CancelledError:
            self._finish(job, CANCELLED)
            raise
        except Exception as exc:
            log.warning("Job %s failed", job.label, exc_info=True)
            job.add_line("Error: " + (str(exc) or type(exc).__name__))
            self._finish(job, FAILED)
        else:
            self._finish(job, FINISHED)

    async def _run_command(self, job: Job, argv: list[str], cwd: str | None = None,
                           timeout: float | None = None, env: dict[str, str] | None = None,
                           on_output: Callable[[str], None] | None = None) -> None:
        proc: asyncio.subprocess.Process | None = None

        async def go() -> int:
            nonlocal proc
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=os.name != "nt",  # so cancelling can stop its children too
            )
            await self._read_output(job, proc, on_output)
            return await proc.wait()

        try:
            code = await asyncio.wait_for(go(), timeout)
        except asyncio.TimeoutError:
            if proc is not None:
                await _stop_process(proc)
            self._finish(job, TIMED_OUT)
            return
        except asyncio.CancelledError:
            if proc is not None:
                await _stop_process(proc)
            self._finish(job, CANCELLED)
            raise
        except Exception as exc:  # e.g. the program doesn't exist
            log.warning("Job %s could not run", job.label, exc_info=True)
            if proc is not None:
                await _stop_process(proc)
            job.add_line("Error: " + (str(exc) or type(exc).__name__))
            self._finish(job, FAILED)
            return
        if code == 0:
            self._finish(job, FINISHED)
        else:
            job.add_line("Exited with code " + str(code))
            self._finish(job, FAILED)

    @staticmethod
    async def _read_output(job: Job, proc: asyncio.subprocess.Process,
                           on_output: Callable[[str], None] | None = None) -> None:
        assert proc.stdout is not None
        pending = ""
        while chunk := await proc.stdout.read(4096):
            text = chunk.decode("utf-8", errors="replace")
            if on_output is not None:
                on_output(text)
            pending += text
            *lines, pending = re.split(r"\r\n|\n|\r", pending)
            for line in lines:
                job.add_line(line)
            pending = pending[-LINE_CHARS * 4:]  # a line with no end can't grow without bound
        job.add_line(pending)

    def _finish(self, job: Job, status: str) -> None:
        job.status = status
        job.finished_at = time.time()
        self._changed(job)
