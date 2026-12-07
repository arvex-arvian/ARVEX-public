""""Make the clips" for the Flow clips skill (`shorts_clips.py`): the checks, the plan and the spoken yes before the
job starts. Methods of `ClipsSkill`, kept here so the skill module stays short."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from ..jobs import TooManyJobs
from ..youtube import flow, storyboard
from ..youtube.flow import FlowError, LogUnreadable
from ..youtube.plan import ShortFolder
from . import SkillContext
from ._shorts_clips_common import (
    CL_ACK,
    CL_ALL_DONE,
    CL_BUSY,
    CL_CHAIN_BROKEN,
    CL_LOG_UNREADABLE,
    CL_NO_JOBS,
    CL_NONE_FIT,
    CL_NOT_APPROVED,
    CL_NOTHING_SPENT,
    CL_OFF,
    CL_PLAN,
    CL_PLAN_PARTIAL,
    CL_SETTING_UP,
    CL_STALE,
    CL_STARTED,
    CL_UNREACHABLE,
    PUSH_PLAN,
    ActiveRun,
    FlowClipsTool,
    _channel_name,
    _push_topic,
)
from .shorts_storyboard import SB_NONE

log = logging.getLogger(f"{__package__}.shorts_clips")  # the skill's own logger, as before the split


class MakeMixin:
    # --- "make the clips" ---

    def _latest(self) -> tuple[ShortFolder, dict, str] | None:
        folder = storyboard.latest(self.shorts_root)
        board = storyboard.read(folder) if folder is not None else None
        return (folder, board, storyboard.state(folder)) if folder is not None and board is not None else None

    async def _make(self, ctx: SkillContext) -> AsyncIterator[str]:
        if self._setting_up:  # a second request must not also be asked and confirmed
            yield CL_SETTING_UP
            return
        self._setting_up = True
        try:
            async for part in self._set_up(ctx):
                yield part
        finally:
            self._setting_up = False

    async def _set_up(self, ctx: SkillContext) -> AsyncIterator[str]:
        if self.active is not None:
            found = await asyncio.to_thread(self._run_rows)
            made = sum(1 for r in found[1] if r.get("state") == flow.OK) if found else 0
            yield CL_BUSY.format(n=made + 1, total=len(self.active.chain.shots))
            return
        latest = await asyncio.to_thread(self._latest)
        if latest is None:
            yield SB_NONE
            return
        folder, board, state = latest
        if state != "approved":
            yield CL_STALE if state == "stale" else CL_NOT_APPROVED  # Flow is not opened
            return
        jobs = getattr(ctx.assistant, "jobs", None)
        if jobs is None:
            yield CL_NO_JOBS
            return
        numbers = [s["n"] for s in storyboard.shots_of(board)]
        try:
            rows = await asyncio.to_thread(flow.safe_rows, folder)
        except LogUnreadable:
            yield CL_LOG_UNREADABLE
            return
        todo = flow.remaining(numbers, rows)
        if todo is None:
            yield CL_CHAIN_BROKEN
            return
        if not todo:
            yield CL_ALL_DONE
            return
        yield CL_ACK
        driver = self._new_driver()
        try:
            await driver.open()
            left = await driver.credits_left()
            cost = await self._cost(driver)
        except FlowError as exc:
            yield self._stop_said(exc.code, 0, 0, 0, 0) + " " + CL_NOTHING_SPENT
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("Flow couldn't be read (%s)", type(exc).__name__)
            yield CL_UNREACHABLE + " " + CL_NOTHING_SPENT
            return
        if cost > self.max_cost:
            yield self._stop_said("cost_jumped", 0, 0, cost, self.max_cost) + " " + CL_NOTHING_SPENT
            return
        spent_today = flow.spent_on(rows, self._now().date().isoformat())
        chain = flow.plan(numbers, rows, left, cost, spent_today, self.cap)
        if not chain.shots:
            yield CL_NONE_FIT.format(left=min(left, chain.cap), cost=cost) + " " + CL_NOTHING_SPENT
            return
        topic = " ".join(str(board.get("topic") or "this Short").split())[:80].lower()
        fields = {"topic": topic, "n": len(chain.shots), "want": chain.want, "seconds": chain.seconds,
                  "cost": cost, "total": chain.total, "balance": left, "after": left - chain.total}
        line = (CL_PLAN if len(chain.shots) == chain.want else CL_PLAN_PARTIAL).format(**fields)
        push = PUSH_PLAN.format(**{**fields, "name": _channel_name(board), "topic": _push_topic(board)})
        refused = await self._ask(ctx, line, push)
        if refused:
            yield refused
            return
        if not await asyncio.to_thread(storyboard.storyboard_approved, folder):  # it can change while he thinks
            yield CL_STALE + " " + CL_NOTHING_SPENT
            return
        run = ActiveRun(folder, chain)
        try:
            run.job_id = jobs.start_task("Flow clips", lambda: self._job(run, driver, board))
        except TooManyJobs:
            yield CL_NO_JOBS
            return
        except Exception as exc:  # noqa: BLE001 - tools paused (the kill switch), or no loop
            log.info("Flow clips didn't start (%s)", type(exc).__name__)
            yield CL_NO_JOBS
            return
        self.active, self.final = run, None
        yield CL_STARTED

    async def _ask(self, ctx: SkillContext, line: str, push: str) -> str | None:
        """The same gate as a tool call: tools paused, switched off, or no clear yes. `push` goes to his phone just
        before the question. None when he said go ahead, else the line to say (the confirmer has already said why
        it was cancelled)."""
        brain = getattr(ctx.assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:
            return "I can't do that just now. " + CL_NOTHING_SPENT
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:
            return "My tools are paused, so I've left it alone. " + CL_NOTHING_SPENT
        await self._push_plan(push)
        tool, args = FlowClipsTool(), {"line": line}
        # check(), not authorize(): authorize passes its speaker into check's safe_only slot
        if (await policy.check(tool, args, brain.confirm, speaker=ctx.speaker)).allowed:
            return None
        if not policy.is_enabled(tool.name):
            return CL_OFF
        return CL_NOTHING_SPENT
