"""The autopilot skill's start-up and shut-down: settings, routine, OK queue (#1745: moved out of autopilot.py)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..autopilot import daily_state, default_jobs, platforms
from ..autopilot import jobs as autopilot_jobs
from ..autopilot.jobs import niche_folder, platform_file, shorts_per_week
from ..autopilot.oks import OkQueue
from ..autopilot.planner import load_asked, load_plan, plan_at
from ..autopilot.routine import Routine, RoutineJob
from ..config import DEFAULT_DB_PATH
from . import SkillContext, env_bool, env_str
from .autopilot_phrases import OKS_FILE, PLANS_DIR, STATE_FILE

log = logging.getLogger("arvex.skills.autopilot")  # the old logger name, so log records read as before #1745


class AutopilotSetupMixin:
    """setup, build_routine, _plan_allows, _in_meeting, close and on_turn of AutopilotSkill (#1745)."""

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        data = Path(getattr(ctx.settings, "db_path", None) or DEFAULT_DB_PATH).parent
        shorts = shorts_per_week(env_str("ARVEX_AUTOPILOT_SHORTS_PER_WEEK", ""))
        self.platform_setting = env_str(platforms.SETTING, "")
        self.platform_list = platforms.allowed(self.platform_setting)
        self.platform_store = platforms.PlatformStore(platform_file(ctx))
        self.routine = self.build_routine(default_jobs(lambda: self._ctx, shorts, self.platform_setting,
                                                       daily=env_bool(daily_state.SETTING, False)),
                                          data / STATE_FILE)
        self.routine.load()
        self.oks = OkQueue(data / OKS_FILE, clock=lambda: self.clock())
        self.oks.load()
        autopilot_jobs.QUEUE = self.oks
        self.plans = data / PLANS_DIR
        self.niche_dir = niche_folder(ctx)
        self.plan_at = plan_at(env_str("ARVEX_AUTOPILOT_PLAN_AT", ""))
        today = self.clock().date()
        self.plan = load_plan(self.plans, today)
        skips, shorts = load_asked(self.plans, today)  # said before the plan was made, kept across a restart
        if skips or shorts:
            self._asked = (today.isoformat(), skips, shorts)
        self.from_env = env_bool("ARVEX_AUTOPILOT", False)
        if self.from_env:
            self.routine.on = True
            log.info("Autopilot is on (ARVEX_AUTOPILOT).")
            self.awake.hold()
            self._ensure_checker()
        return True

    def build_routine(self, jobs: list[RoutineJob], state_path: Path) -> Routine:
        """The routine, reading ARVEX's job manager, pause switch, meeting notes and notifier as it goes."""
        return Routine(
            jobs, state_path,
            clock=lambda: self.clock(),
            runner=lambda: getattr(self._ctx.assistant, "jobs", None),
            tools_paused=lambda: bool(getattr(getattr(self._ctx.assistant, "pause", None), "paused", False)),
            in_meeting=self._in_meeting,
            notify=self._notify,
            budget_ok=self._plan_allows,
        )

    def _plan_allows(self, key: str) -> bool:
        """The routine's budget hook: today's plan holds a job back (#977). No plan yet means yes."""
        today = self.clock().date().isoformat()
        if self._asked[0] == today and key in self._asked[1]:
            return False  # "skip the email check today" said before the plan was made
        plan = self.plan
        return plan is None or plan.day != today or plan.allows(key)

    def _in_meeting(self) -> bool:
        running = getattr(self._ctx.assistant, "notes_running", None)
        return bool(running()) if callable(running) else False

    async def close(self) -> None:
        self.routine.on = False
        if autopilot_jobs.QUEUE is self.oks:
            autopilot_jobs.QUEUE = None
        self.awake.release()
        task, self._task = self._task, None
        while task is not None and not task.done():  # see pc_health: a cancel can be dropped before 3.12
            task.cancel()
            await asyncio.wait({task}, timeout=0.1)

    def on_turn(self) -> None:
        self._turn += 1
