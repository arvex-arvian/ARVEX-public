"""The autopilot routine (#973): named jobs on a schedule, run one at a time in the background.

Each job has one schedule: every hour, daily at HH:MM, on set weekdays at HH:MM, or monthly on one day at HH:MM.
Times are the PC's local wall-clock time, read as naive datetimes, so a daylight-saving change moves nothing: a slot is
"the most recent scheduled time at or before now", and a job is due when that slot is newer than the
last slot it handled. That one rule gives the catch-up too: after the PC was off for ten hours only the
newest missed slot is due, so the job runs once.

The last slot, last run, failure count and last result line of each job are kept in
`data/autopilot/state.json`, so a restart never runs a slot twice. A missing or broken file is logged and
read as "never ran". Each run also adds one line to `data/autopilot/log.jsonl`: time, job and result.

A slot is skipped, not queued, while tools are paused, while meeting notes run, or when the budget hook
`may_run()` says no. A job whose piece isn't built yet (`run=None`, or it raises `NotBuiltYet`) is
skipped quietly and never counts as a failure. Three failures in a row pause a job, with one note.
`run_now()` starts one job by hand ("run the email check now") under the same rules. A run by hand ends with one
note of its result; a scheduled run does too when its job says `announce=True`.

This module decides what may run and when; `arvex/jobs.py` runs it.

Split in #1735: the schedules live in `schedule.py`, the jobs and result lines in `routine_job.py`, the state
file and the read-only questions in `routine_state.py`, starting a run in `routine_start.py`. Every name that moved
is imported back here, so `from arvex.autopilot.routine import X` works. What a run does once started stays here,
with `RUN_TIMEOUT` and the `LOG_*` limits it reads, where tests patch them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from .routine_job import (  # noqa: F401
    _SPOKEN,
    ALREADY_RUNNING,
    BUSY,
    CANCELLED,
    FAILED,
    MAX_FAILURES,
    MEETING,
    NO_BUDGET,
    NOT_BUILT,
    NOT_BUILT_LINE,
    NOT_READY,
    OK,
    RESULT_CHARS,
    STARTED,
    TOOLS_PAUSED,
    UNKNOWN,
    JobRunner,
    JobState,
    NotBuiltYet,
    RoutineJob,
    _iso,
    _time,
    done_note,
    may_run,
    not_built_line,
    paused_note,
    result_line,
    spoken_name,
)
from .routine_start import RoutineStart
from .routine_state import LOG_FILE, RoutineBase, _write_json  # noqa: F401
from .schedule import (  # noqa: F401
    DEFAULT_DAYS,
    FRI,
    MON,
    SAT,
    SUN,
    THU,
    TUE,
    WED,
    Daily,
    Hourly,
    Monthly,
    Schedule,
    Weekly,
)

log = logging.getLogger(__name__)

NOTIFY_TIMEOUT = 60.0
RUN_TIMEOUT = 600.0  # seconds one job may take before it counts as failed
LOG_MAX_BYTES = 256 * 1024  # past this the log keeps only its newest LOG_KEEP lines
LOG_KEEP = 1000


@dataclass
class Routine(RoutineStart):
    # -- one run

    def _body(self, job: RoutineJob, by_hand: bool = False) -> Callable[[], Awaitable[None]]:
        async def body() -> None:
            assert job.run is not None
            try:
                result = await asyncio.wait_for(job.run(), RUN_TIMEOUT)
            except NotBuiltYet as exc:
                log.info("Autopilot: %s is not built yet; skipped.", job.key)
                await self._record(job, not_built_line(exc), by_hand)
                return  # finished quietly; the failure count stays as it was
            except asyncio.CancelledError:
                log.info("Autopilot: %s was cancelled.", job.key)  # by voice or the kill switch: no failure
                raise
            except Exception:
                await self._record(job, "failed", by_hand)
                await self._finished(job, FAILED)
                raise  # jobs.py logs it and marks the job failed
            await self._record(job, result_line(result), by_hand or job.announce)
            await self._finished(job, OK)

        return body

    async def _record(self, job: RoutineJob, line: str, note: bool) -> None:
        """Keep the result line in the state and the log. With `note` (a run by hand, or a job that announces
        itself and worked) it also goes out as one note."""
        self._state(job).last_result = line
        entry = {"time": _iso(self.clock()), "job": job.key, "result": line}
        try:
            await asyncio.to_thread(_append_log, self.log_path, entry)
        except OSError as exc:
            log.warning("The autopilot log could not be written (%s)", type(exc).__name__)
        await self.save()
        if note and self.notify is not None:
            try:
                await asyncio.wait_for(self.notify(done_note(job, line)), NOTIFY_TIMEOUT)
            except Exception as exc:  # noqa: BLE001 - the result is kept either way
                log.warning("The autopilot result note could not be sent (%s)", type(exc).__name__)

    async def _finished(self, job: RoutineJob, outcome: str) -> None:
        state = self._state(job)
        if outcome == OK:
            if state.failures:
                state.failures = 0
                await self.save()
            return
        state.failures += 1
        log.warning("Autopilot: %s failed (%d in a row).", job.key, state.failures)
        await self.save()
        if state.failures == MAX_FAILURES:
            log.warning("Autopilot: %s is paused after %d failures in a row.", job.key, MAX_FAILURES)
            if self.notify is not None:
                try:
                    await asyncio.wait_for(self.notify(paused_note(job)), NOTIFY_TIMEOUT)
                except Exception as exc:  # noqa: BLE001 - the job is paused either way
                    log.warning("The autopilot pause note could not be sent (%s)", type(exc).__name__)


def _append_log(path: Path, entry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    if path.stat().st_size > LOG_MAX_BYTES:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)[-LOG_KEEP:]
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text("".join(lines), encoding="utf-8")
        os.replace(tmp, path)
