"""The autopilot routine's saved state and what it can tell about its jobs (#973).

`RoutineBase` holds the fields, `state.json` and the read-only questions (what is running, paused, next);
`routine.Routine` adds starting and finishing runs. Moved out of `routine.py` (#1735).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..jobs import RUNNING
from .routine_job import (
    MAX_FAILURES,
    MEETING,
    NOT_BUILT_LINE,
    TOOLS_PAUSED,
    JobRunner,
    JobState,
    RoutineJob,
    _iso,
    _time,
    may_run,
    result_line,
)

log = logging.getLogger(__name__)

LOG_FILE = "log.jsonl"  # next to state.json


@dataclass
class RoutineBase:
    jobs: Sequence[RoutineJob]
    state_path: Path
    clock: Callable[[], datetime] = datetime.now  # naive local wall-clock time
    runner: Callable[[], JobRunner | None] = lambda: None  # None until ARVEX's job manager exists
    tools_paused: Callable[[], bool] = lambda: False
    in_meeting: Callable[[], bool] = lambda: False
    budget_ok: Callable[[str], bool] = may_run
    notify: Callable[[str], Awaitable[None]] | None = None
    on: bool = False
    state: dict[str, JobState] = field(default_factory=dict)
    _current: tuple[RoutineJob, str] | None = field(default=None, init=False)  # (job, jobs.py id) running
    _save_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    def __post_init__(self) -> None:
        keys = [j.key for j in self.jobs]
        if len(set(keys)) != len(keys):
            raise ValueError("Two autopilot jobs share a key.")

    # -- state.json

    def load(self) -> None:
        """Read the saved state. Missing or broken: logged, and every job reads as never ran."""
        self.state = {j.key: JobState() for j in self.jobs}
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("Autopilot state could not be read (%s); every job counts as never ran.",
                        type(exc).__name__)
            return
        saved = raw.get("jobs") if isinstance(raw, dict) else None
        if not isinstance(saved, dict):
            log.warning("Autopilot state has an unknown shape; every job counts as never ran.")
            return
        for key, entry in saved.items():
            if key not in self.state or not isinstance(entry, dict):
                continue
            try:
                failures = entry.get("failures", 0)
                result = entry.get("last_result")
                self.state[key] = JobState(_time(entry.get("last_slot")), _time(entry.get("last_run")),
                                           failures if isinstance(failures, int) and failures > 0 else 0,
                                           result_line(result) if isinstance(result, str) else None)
            except (TypeError, ValueError):
                log.warning("Autopilot state for one job is broken; it counts as never ran.")

    async def save(self) -> bool:
        """Write the state (atomically). False, logged, if the disk said no: the routine carries on."""
        data = {"jobs": {key: {"last_slot": _iso(s.last_slot), "last_run": _iso(s.last_run),
                               "failures": s.failures, "last_result": s.last_result}
                         for key, s in self.state.items()}}
        async with self._save_lock:
            try:
                await asyncio.to_thread(_write_json, self.state_path, data)
                return True
            except OSError as exc:
                log.warning("Autopilot state could not be saved (%s)", type(exc).__name__)
                return False

    def _state(self, job: RoutineJob) -> JobState:
        return self.state.setdefault(job.key, JobState())

    def job(self, key: str) -> RoutineJob | None:
        return next((j for j in self.jobs if j.key == key), None)

    def last_results(self) -> list[tuple[RoutineJob, str]]:
        """Each job's last result line, in schedule order; jobs with none yet are left out."""
        return [(j, r) for j in self.jobs if (r := self._state(j).last_result)]

    @property
    def log_path(self) -> Path:
        return self.state_path.with_name(LOG_FILE)

    # -- what is going on

    def running(self) -> RoutineJob | None:
        """The autopilot job running now, if any (it may still finish after the autopilot is turned off)."""
        if self._current is None:
            return None
        job, job_id = self._current
        runner = self.runner()
        found = runner.get(job_id) if runner is not None else None
        if found is None or getattr(found, "status", None) != RUNNING:
            self._current = None
            return None
        return job

    def hold_reason(self) -> str | None:
        """Why nothing may start right now (for every job), or None."""
        if self.tools_paused():
            return TOOLS_PAUSED
        if self.in_meeting():
            return MEETING
        return None

    def paused(self) -> list[RoutineJob]:
        return [j for j in self.jobs if self._state(j).failures >= MAX_FAILURES]

    def unpause(self) -> list[RoutineJob]:
        """Clear every paused job. Returns the ones that were paused. Call save() after."""
        cleared = self.paused()
        for job in cleared:
            self._state(job).failures = 0
        return cleared

    def scheduled(self) -> list[RoutineJob]:
        """The jobs Dilshan can see: built, not paused, and the last run didn't say "not built yet"."""
        return [j for j in self.jobs if j.run is not None and self._state(j).failures < MAX_FAILURES
                and not (self._state(j).last_result or "").startswith(NOT_BUILT_LINE)]

    def _due(self, job: RoutineJob, now: datetime) -> datetime | None:
        """The slot `job` should handle now, or None."""
        slot = job.schedule.latest(now)
        last = self._state(job).last_slot
        return slot if last is None or slot > last else None

    def next_up(self, skip: RoutineJob | None = None) -> tuple[RoutineJob, datetime] | None:
        """The next scheduled job and when it starts (now or earlier: it's due)."""
        now = self.clock()
        best: tuple[RoutineJob, datetime] | None = None
        for job in self.scheduled():
            if job is skip:
                continue
            at = now if self._due(job, now) is not None else job.schedule.after(now)
            if best is None or at < best[1]:
                best = (job, at)
        return best


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=1), encoding="utf-8")
    os.replace(tmp, path)
