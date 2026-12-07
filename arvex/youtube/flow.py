"""The Flow clip chain (#1109): one clip per storyboard shot, each starting from the last frame of the one before,
inside the free daily credits.

No browser here: the plan, the credit cap, the ledger and the report. The page is driven by a `FlowDriver`
(`flow_driver.py`), and tests pass a fake one. Nothing in this module can buy credits: it never asks the driver for
anything except "read the balance", "read the cost" and "make this one clip".

- `clips/shot-NN.mp4` are the clips, `clips/shot-NN-last.png` the frame the next clip starts from (grabbed locally with
  ffmpeg), `flow_log.json` the ledger and `flow_report.md` the report, all in the Short's folder.
- The ledger is a JSON list with one row per shot: `{"shot", "state": "started|ok|failed", "cost", "credits_before",
  "credits_after", "seconds", "at"}`. The `started` row is saved BEFORE Generate is pressed. A shot left at `started`
  (a crash, the kill switch) counts as spent and failed, and is never run again on its own: that is what stops one
  clip's credits being spent twice. To make a shot again, Dilshan removes its row by hand.
- The cap is the smallest of the balance Flow shows, `ARVEX_FLOW_DAILY_CREDITS` (never above 50) minus what today's
  rows already spent, and nothing more. It is checked before the plan, and again before every clip.

The run lives here; the rest was split out (#1767) into `flow_ledger` (settings, errors, files, the ledger),
`flow_plan` (the plan) and `flow_report` (credits used, the report). Every name that moved is imported back, so
`from arvex.youtube.flow import X` works.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from . import storyboard
from .ffmpeg import FfmpegError, Runner, run_ffmpeg
from .flow_ledger import (  # noqa: F401
    CLIP_SECONDS,
    CLIP_TIMEOUT,
    CLIPS,
    DEFAULT_COST,
    FAILED,
    FRAME_TIMEOUT,
    LOG,
    MAX_DAILY,
    OK,
    REPORT,
    STARTED,
    FlowClipFailed,
    FlowClipTimeout,
    FlowCostUnread,
    FlowError,
    FlowHumanCheck,
    FlowPageChanged,
    FlowPaidDialog,
    FlowSignedOut,
    FlowUnreachable,
    LogUnreadable,
    _write_log,
    clip_path,
    clips_dir,
    daily_cap,
    last_frame_path,
    put_row,
    read_log,
    safe_rows,
    spent_on,
)
from .flow_plan import ClipPlan, plan, remaining  # noqa: F401
from .flow_report import (  # noqa: F401
    STOP_NOTES,
    CreditTally,
    ShotCost,
    _count,
    continuity_of,
    credit_tally,
    difference_note,
    write_report,
)
from .plan import ShortFolder

if TYPE_CHECKING:
    from .flow_driver import FlowDriver

log = logging.getLogger(__name__)


# --- the run ---

@dataclass
class ChainResult:
    made: int = 0  # clips kept
    total: int = 0  # clips planned
    spent: int = 0  # credits this run spent, a failed clip's too
    seconds: float = 0.0
    stop: str | None = None  # None when every planned clip is done, else the code of why it stopped
    stop_shot: int | None = None
    credits_left: int | None = None
    detail: dict = field(default_factory=dict)  # {"cost": now, "planned": before} for a cost that jumped


async def run_chain(folder: ShortFolder, driver: FlowDriver, chain: ClipPlan, stop: asyncio.Event,
                    *, cap: int, now: Callable[[], datetime] = datetime.now,
                    clock: Callable[[], float] = time.monotonic, runner: Runner = run_ffmpeg,
                    timeout: float = CLIP_TIMEOUT, model: str = "lite") -> ChainResult:
    """Make `chain.shots` one after the other. Stops at the first problem, never retries a clip, and checks before
    each clip: not stopped, the storyboard still approved, the ledger and the balance on screen still cover it,
    and the cost still what was planned. Returns what happened; only CancelledError (the kill switch) and an
    unreadable ledger escape."""
    result = ChainResult(total=len(chain.shots))
    board = await asyncio.to_thread(storyboard.read, folder)
    usable = storyboard.shots_of(board) if board else []
    numbers = [s["n"] for s in usable]
    prompts = {s["n"]: storyboard.prompt_text(s["veo"]) for s in usable}
    await asyncio.to_thread(clips_dir(folder).mkdir, exist_ok=True)
    for shot in chain.shots:
        if stop.is_set():
            result.stop, result.stop_shot = "stopped", shot
            break
        if not await asyncio.to_thread(storyboard.storyboard_approved, folder):
            result.stop, result.stop_shot = "board_changed", shot
            break
        today = now().date().isoformat()
        rows = await asyncio.to_thread(safe_rows, folder)
        if spent_on(rows, today) + chain.cost_each > daily_cap(cap) or shot not in (remaining(numbers, rows) or []):
            result.stop, result.stop_shot = "cap_reached", shot
            break
        try:
            left = await driver.credits_left()
            cost = await driver.clip_cost(model)
        except FlowError as exc:
            result.stop, result.stop_shot = exc.code, shot
            break
        result.credits_left = left
        if cost > chain.cost_each:
            result.stop, result.stop_shot, result.detail = "cost_jumped", shot, {"cost": cost,
                                                                               "planned": chain.cost_each}
            break
        if left < chain.cost_each or left < cost:
            result.stop, result.stop_shot = "cap_reached", shot
            break
        before = numbers.index(shot) - 1 if shot in numbers else -1
        start_image = last_frame_path(folder, numbers[before]) if before >= 0 else None
        if start_image is not None and not start_image.is_file():
            result.stop, result.stop_shot = "frame_failed", numbers[before]  # the frame the chain needs is gone
            break
        prompt = prompts.get(shot, "")
        row = {"shot": shot, "state": STARTED, "cost": chain.cost_each, "credits_before": left,
               "credits_after": None, "seconds": None, "at": now().isoformat(timespec="seconds")}
        await asyncio.to_thread(put_row, folder, row)  # before Generate: a crash from here on counts as spent
        result.spent += chain.cost_each
        began = clock()
        out = clip_path(folder, shot)
        try:
            await driver.make_clip(prompt, CLIP_SECONDS, start_image, out, timeout)
            if not out.is_file() or out.stat().st_size == 0:
                raise FlowClipFailed("no clip file saved")
        except FlowError as exc:
            await asyncio.to_thread(put_row, folder, {**row, "state": FAILED, "seconds": round(clock() - began, 1)})
            result.stop, result.stop_shot = exc.code, shot
            break
        row = {**row, "state": OK, "seconds": round(clock() - began, 1)}
        try:
            row["credits_after"] = await driver.credits_left()
            result.credits_left = row["credits_after"]
        except FlowError:
            pass  # the clip is kept; the next clip's own check reads the balance again
        await asyncio.to_thread(put_row, folder, row)
        result.made += 1
        result.seconds += row["seconds"]
        try:
            await runner(["-sseof", "-0.1", "-i", str(out), "-frames:v", "1", "-update", "1",
                          str(last_frame_path(folder, shot))], FRAME_TIMEOUT)
        except FfmpegError as exc:
            log.warning("Flow chain: no last frame for shot %d (%s)", shot, exc)
            result.stop, result.stop_shot = "frame_failed", shot
            break
    return result
