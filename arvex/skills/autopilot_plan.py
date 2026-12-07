"""The autopilot skill's daily plan: read it out, skip a job, extra Shorts (#1745: moved out of autopilot.py)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from ..autopilot.planner import BUSY_OKS, MAX_SHORTS_TODAY, make_plan, plan_line, save_asked, save_plan
from ..autopilot.routine import STARTED, RoutineJob

log = logging.getLogger("arvex.skills.autopilot")  # the old logger name, so log records read as before #1745


class AutopilotPlanMixin:
    """answer_plan, _runs_today, plan_if_due, extra_short and _save_plan of AutopilotSkill (#1745)."""

    async def answer_plan(self, request: str) -> str:
        """Today's plan (#977): read it out, skip a job today, or ask for extra Shorts today."""
        today = self.clock().date().isoformat()
        if request == "show":
            names = [j.key for j in self.routine.scheduled() if self._runs_today(j)]
            plan = self.plan if self.plan is not None and self.plan.day == today else None
            return plan_line(plan, names, self.clock(), self.plan_at)
        kind, _, value = request.partition(":")
        day, skips, shorts = self._asked if self._asked[0] == today else (today, {}, 0)
        if kind == "skip":
            skips = {**skips, value: "you said skip it today"}
            said = f"OK, no {value.replace('_', ' ').replace('short', 'Short')} today."
        else:
            waiting = len(self.oks.waiting())
            if waiting > BUSY_OKS:  # the planner's rule holds all day, not only when the plan is made
                return f"Not today: {waiting} things wait for your OK."
            if value_skipped := skips.get("short"):
                return f"Not today: {value_skipped}."
            shorts = min(int(value), MAX_SHORTS_TODAY)
            said = (f"OK, {shorts} extra Short{'s' if shorts != 1 else ''} today, one at a time when nothing else "
                    "is running.")
        self._asked = (day, skips, shorts)
        plan = self.plan
        if plan is None or plan.day != today:  # no plan yet: kept on disk so a restart before 7 AM still knows
            try:
                await asyncio.to_thread(save_asked, self.plans, self.clock().date(), skips, shorts)
            except OSError as exc:
                log.warning("What you said about today's plan could not be saved (%s)", type(exc).__name__)
        if plan is not None and plan.day == today:
            plan.skip.update(skips)
            if kind == "shorts":
                if not plan.allows("short"):
                    return f"Not today: {plan.skip['short']}."
                plan.shorts = shorts
            await self._save_plan()
        return said

    def _runs_today(self, job: RoutineJob) -> bool:
        """Whether `job` has a slot on today's date (a Short on Mon, Wed, Fri only, by default)."""
        now = self.clock()
        start = datetime.combine(now.date(), datetime.min.time())
        return job.schedule.after(start - timedelta(seconds=1)).date() == now.date()

    async def plan_if_due(self) -> None:
        """Make today's plan at the plan time, or on the first check after it."""
        now = self.clock()
        today = now.date().isoformat()
        if (self.plan is not None and self.plan.day == today) or now.time() < self.plan_at:
            return
        skips, shorts = (self._asked[1], self._asked[2]) if self._asked[0] == today else ({}, 0)
        self.plan = make_plan(now.date(), len(self.oks.waiting()), skips, shorts)
        log.info("Autopilot: today's plan is made (%d jobs held back).", len(self.plan.skip))
        await self._save_plan()

    async def extra_short(self) -> None:
        """Start one of the extra Shorts asked for today when nothing else is running."""
        plan = self.plan
        if (plan is None or plan.shorts <= 0 or plan.day != self.clock().date().isoformat()
                or not plan.allows("short") or self.routine.running() is not None
                or len(self.oks.waiting()) > BUSY_OKS):
            return
        if await self.routine.run_now("short") == STARTED:
            plan.shorts -= 1
            await self._save_plan()

    async def _save_plan(self) -> None:
        if self.plan is None:
            return
        try:
            await asyncio.to_thread(save_plan, self.plans, self.plan)
        except OSError as exc:
            log.warning("Today's autopilot plan could not be saved (%s)", type(exc).__name__)
