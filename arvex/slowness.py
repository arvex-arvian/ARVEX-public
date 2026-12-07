"""What made a reply slow, and why: the "Why slow?" card on the face and the phone Dashboard.

Each reply ARVEX speaks (or shows, for a typed or phone turn) is timed in steps: speech to text, the
wait for the answer to start (the brain, or a local command), and the voice making the first sentence.
The step that took longest and the laptop's CPU during the reply give a plain-English reason, like
"The AI service took 3.2 s to start answering". Only the last few replies are kept, in memory, and
nothing the user said is stored: only times, the kind of step and the command's name.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

KEEP = 20  # replies remembered since start-up
SLOW_TOTAL = 3.0  # seconds to the first word (from the end of the pause, or the typed message) that count as slow
# A step longer than this is "slow" on its own, even when the total is fine.
SLOW_STEP = {"stt": 1.5, "brain": 2.5, "skill": 2.0, "voice": 1.2}
CPU_BUSY = 85.0  # percent: above this the laptop itself is named as a cause


@dataclass(frozen=True)
class Reply:
    """One timed reply. Steps are in seconds; a step that didn't happen is left out."""

    at: float  # wall clock, for the time shown
    total: float  # seconds to the first word (or to the answer, with no voice)
    steps: dict[str, float]  # "stt", "brain" or "skill", "voice"
    what: str  # "brain", or the local command's (skill's) name
    cpu: float | None  # the laptop's CPU percent during the reply, None when unknown
    failed: bool = False  # the AI service didn't answer

    @property
    def slowest(self) -> str | None:
        return max(self.steps, key=lambda k: self.steps[k]) if self.steps else None

    @property
    def slow(self) -> bool:
        return (self.failed or self.total >= SLOW_TOTAL
                or any(s >= SLOW_STEP.get(k, SLOW_TOTAL) for k, s in self.steps.items()))

    @property
    def reason(self) -> str:
        return explain(self)

    def as_dict(self) -> dict:
        return {"time": time.strftime("%H:%M:%S", time.localtime(self.at)), "total": round(self.total, 1),
                "steps": {k: round(v, 1) for k, v in self.steps.items()}, "what": self.what,
                "cpu": None if self.cpu is None else round(self.cpu), "slow": self.slow,
                "slowest": self.slowest, "reason": self.reason}


def _busy(cpu: float | None) -> bool:
    return cpu is not None and cpu >= CPU_BUSY


def explain(r: Reply) -> str:
    """Why `r` was slow, in one or two short sentences ARVEX can say."""
    if r.failed:
        return "The AI service didn't answer: the internet or the service was down."
    if not r.slow:
        return "Quick: nothing held it up."
    step = r.slowest
    took = r.steps.get(step, r.total) if step else r.total
    if step == "stt":
        first = f"Turning your speech into text took {took:.1f} s."
        if not _busy(r.cpu):
            first += " A long sentence takes longer."
    elif step == "brain":
        first = f"The AI service took {took:.1f} s to start answering: a slow network or a busy service."
    elif step == "skill":
        first = f"The {r.what.replace('_', ' ')} command took {took:.1f} s: it waits on a website or the PC."
    elif step == "voice":
        first = f"The voice took {took:.1f} s to make the first sentence: it comes over the internet."
    else:
        first = f"That reply took {r.total:.1f} s."
    if _busy(r.cpu):
        first += f" The laptop's CPU was {r.cpu:.0f}% busy, which slows everything."
    return first


def _cpu_percent() -> float | None:
    """The CPU percent since the last call (psutil, non-blocking); None without psutil."""
    try:
        import psutil
        return float(psutil.cpu_percent(interval=None))
    except Exception:  # noqa: BLE001 - psutil missing or no reading: the reason just leaves the CPU out
        return None


class SpeedLog:
    """The last KEEP timed replies, newest last."""

    def __init__(self, cpu: Callable[[], float | None] = _cpu_percent, clock: Callable[[], float] = time.time) -> None:
        self._cpu = cpu
        self._clock = clock
        self._replies: deque[Reply] = deque(maxlen=KEEP)

    def start(self) -> None:
        """A reply starts: from here the next CPU reading covers this reply."""
        self._cpu()

    def add(self, total: float, steps: dict[str, float], what: str = "brain", failed: bool = False) -> Reply:
        reply = Reply(self._clock(), max(total, 0.0), {k: max(v, 0.0) for k, v in steps.items()},
                      what, self._cpu(), failed)
        self._replies.append(reply)
        if reply.slow:
            log.info("Slow reply (%.1f s): %s", reply.total, reply.reason)
        return reply

    def recent(self, limit: int = KEEP) -> list[Reply]:
        """Newest first."""
        return list(reversed(self._replies))[:limit]

    def last_slow(self) -> Reply | None:
        return next((r for r in reversed(self._replies) if r.slow), None)
