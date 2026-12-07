"""Running the cases through one brain (#26): one at a time, so the timings are honest and free tiers aren't
flooded. Each case has a time limit; a brain that fails several in a row stops the run with one line."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ..brain.local import BACKUP_MAX_TOKENS
from ..providers import ProviderError
from .cases import Case
from .grade import grade

CASE_SECONDS = 60.0
MAX_ERRORS_IN_A_ROW = 3
REPLY_CHARS = 500  # what the results file keeps of each reply


class RunAborted(Exception):
    """The brain kept failing. The message is one line, safe to print (no key, no prompt)."""


@dataclass
class Result:
    id: str
    category: str
    passed: bool
    failed: list[str] = field(default_factory=list)
    error: str | None = None
    ttft_ms: float | None = None
    total_ms: float | None = None
    reply: str = ""


async def _ask(provider, system: str, case: Case, clock: Callable[[], float]) -> tuple[str, float | None, float]:
    """The whole reply, the time to its first visible text and the total time, both in ms."""
    start, first, parts = clock(), None, []
    async for piece in provider.stream(system, case.messages(), BACKUP_MAX_TOKENS):
        if first is None and piece.strip():
            first = clock()
        parts.append(piece)
    end = clock()
    return "".join(parts), (None if first is None else (first - start) * 1000), (end - start) * 1000


async def run_case(provider, system: str, case: Case, seconds: float = CASE_SECONDS,
                   clock: Callable[[], float] = time.monotonic) -> Result:
    """One case, graded. A provider error or a timeout makes it an error, never a crash."""
    try:
        reply, ttft, total = await asyncio.wait_for(_ask(provider, system, case, clock), timeout=seconds)
    except ProviderError as exc:
        return Result(case.id, case.category, False, ["error"], str(exc)[:200])
    except asyncio.TimeoutError:
        return Result(case.id, case.category, False, ["error"], f"no answer within {seconds:g} s")
    failed = grade(case, reply)
    return Result(case.id, case.category, not failed, failed, None, ttft, total, reply.strip()[:REPLY_CHARS])


async def run(provider, system: str, cases: list[Case], seconds: float = CASE_SECONDS,
              clock: Callable[[], float] = time.monotonic,
              progress: Callable[[Result], None] | None = None) -> list[Result]:
    """Every case in order. RunAborted after MAX_ERRORS_IN_A_ROW errors in a row."""
    results: list[Result] = []
    in_a_row = 0
    for case in cases:
        result = await run_case(provider, system, case, seconds, clock)
        results.append(result)
        if progress is not None:
            progress(result)
        in_a_row = in_a_row + 1 if result.error else 0
        if in_a_row >= MAX_ERRORS_IN_A_ROW:
            raise RunAborted(f"{provider.name} failed {in_a_row} cases in a row ({result.error}); run stopped.")
    return results
