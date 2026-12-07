"""A background job and its limits, split out of `arvex/jobs.py` (#1731).

`from arvex.jobs import X` keeps working for every name here.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

RUNNING, FINISHED, FAILED, CANCELLED, TIMED_OUT = "running", "finished", "failed", "cancelled", "timed out"

MAX_JOBS = 20  # jobs kept in memory; the oldest finished ones are dropped first
TAIL_LINES = 20  # lines of output kept per job
LINE_CHARS = 200  # each kept line is cut to this length
MAX_LABEL_CHARS = 40
KILL_GRACE_SECONDS = 3.0  # how long a cancelled process gets to stop before it is killed


class TooManyJobs(Exception):
    """Every slot is taken by a job that is still running."""


@dataclass
class Job:
    id: str
    label: str
    started_at: float
    status: str = RUNNING
    finished_at: float | None = None
    tail: deque[str] = field(default_factory=lambda: deque(maxlen=TAIL_LINES))

    @property
    def output_tail(self) -> list[str]:
        return list(self.tail)

    def add_line(self, line: str) -> None:
        line = line.rstrip()
        if line:
            self.tail.append(line[:LINE_CHARS])
