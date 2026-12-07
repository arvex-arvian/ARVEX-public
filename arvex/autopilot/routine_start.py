"""Starting the autopilot routine's runs (#973): the scheduled pass and a run by hand.

`routine.Routine` adds what a run does once started (`_body`, the result and the failure count). Moved out of
`routine.py` (#1735).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .routine_job import (
    ALREADY_RUNNING,
    BUSY,
    MAX_FAILURES,
    NO_BUDGET,
    NOT_BUILT,
    NOT_READY,
    STARTED,
    UNKNOWN,
    RoutineJob,
)
from .routine_state import RoutineBase

log = logging.getLogger(__name__)


@dataclass
class RoutineStart(RoutineBase):
    # -- one pass

    async def tick(self) -> RoutineJob | None:
        """Start the next due job if nothing autopilot is running. Returns the job started."""
        if not self.on or self.running() is not None:
            return None
        runner = self.runner()
        if runner is None:
            return None  # ARVEX is still starting
        now = self.clock()
        due = [(job, slot) for job in self.jobs if self._state(job).failures < MAX_FAILURES
               and (slot := self._due(job, now)) is not None]
        if not due:
            return None
        changed = False
        reason = self.hold_reason()
        for job, slot in due:
            state = self._state(job)
            if job.run is None:
                log.info("Autopilot: %s is not built yet; skipped.", job.key)
                state.last_slot, changed = slot, True
                continue
            if reason is not None or not self.budget_ok(job.key):
                log.info("Autopilot: %s skipped this slot (%s).", job.key, reason or "budget says no")
                state.last_slot, changed = slot, True
                continue
            try:
                job_id = runner.start_task(job.label, self._body(job))
            except Exception as exc:  # noqa: BLE001 - ToolsPaused, TooManyJobs: try again next pass
                log.warning("Autopilot: %s could not start (%s); trying again later.", job.key, type(exc).__name__)
                break
            log.info("Autopilot: started %s.", job.key)
            self._current = (job, job_id)
            state.last_slot, state.last_run = slot, now
            await self.save()
            return job
        if changed:
            await self.save()
        return None

    async def run_now(self, key: str) -> str:
        """Start one job by hand, now, under the usual rules: holds, budget, one autopilot job at a time.

        Works with the autopilot off too, and on a paused job (a success un-pauses it). The slot it was due
        for stays due. Returns STARTED, or why not: a hold reason, ALREADY_RUNNING, BUSY, NO_BUDGET,
        NOT_BUILT, NOT_READY (ARVEX is still starting or can't take a job) or UNKNOWN."""
        job = self.job(key)
        if job is None:
            return UNKNOWN
        if job.run is None:
            return NOT_BUILT
        running = self.running()
        if running is not None:
            return ALREADY_RUNNING if running is job else BUSY
        reason = self.hold_reason()
        if reason is not None:
            return reason
        if not self.budget_ok(job.key):
            return NO_BUDGET
        runner = self.runner()
        if runner is None:
            return NOT_READY
        try:
            job_id = runner.start_task(job.label, self._body(job, by_hand=True))
        except Exception as exc:  # noqa: BLE001 - ToolsPaused, TooManyJobs
            log.warning("Autopilot: %s could not start by hand (%s).", job.key, type(exc).__name__)
            return NOT_READY
        log.info("Autopilot: started %s by hand.", job.key)
        self._current = (job, job_id)
        self._state(job).last_run = self.clock()
        await self.save()
        return STARTED
