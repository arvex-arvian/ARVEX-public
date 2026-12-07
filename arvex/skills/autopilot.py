"""'Start / stop the autopilot', 'is the autopilot on?', 'what's the autopilot doing?' (#973),
'run the email check now', 'make a Short now' (#974), and the final OKs (#976): 'what's waiting for my OK?',
then 'yes, send it', 'not now' or 'drop it', and the daily plan (#977): 'what's the autopilot plan?',
'skip the Short today', 'make two Shorts today', and 'what did the autopilot do today?' (#980), and
'run the niche scan' / 'what did the niche scan find?' (#975), 'run the shop check now' (#1077), and the round-3
platforms (#1090): 'any news on my platforms?', 'check Redbubble', 'check my platforms now', 'stop checking Legiit' /
'start checking Legiit'.

The engine is `arvex/autopilot/routine.py` and the jobs are `arvex/autopilot/jobs.py`; this skill switches
it on and off, runs its checker in the background and answers in one short line, with no call to Claude.
Off by default: ARVEX_AUTOPILOT=1 turns it on at start, and a voice switch lasts until the next restart. The
face gets nothing new: an autopilot job shows in the job strip like any background job, and never turns
the face to thinking. A job run by hand ends with one note that gives its result line.

Most of the code now lives in the autopilot_* modules (AutopilotSkill is built from their mixins); their names
are imported back here so `arvex.skills.autopilot` keeps working (#1745).
"""

from __future__ import annotations

import asyncio
import logging
import re  # noqa: F401
from collections.abc import Callable
from datetime import datetime, timedelta  # noqa: F401
from pathlib import Path  # noqa: F401

from .. import lifeline  # noqa: F401
from ..autopilot import default_jobs, platforms
from ..autopilot import jobs as autopilot_jobs  # noqa: F401
from ..autopilot.awake import StayAwake
from ..autopilot.jobs import PLATFORM_REF, PLATFORM_SCHEDULE, niche_folder, platform_file, shorts_per_week  # noqa: F401
from ..autopilot.niche import SAID_UNREADABLE
from ..autopilot.niche import latest_line as niche_latest_line
from ..autopilot.oks import BY_HAND, OkItem, OkQueue, item_line, waiting_line  # noqa: F401
from ..autopilot.planner import (  # noqa: F401
    BUSY_OKS,
    MAX_SHORTS_TODAY,
    DayPlan,
    load_asked,
    load_plan,
    make_plan,
    plan_at,
    plan_line,
    save_asked,
    save_plan,
)
from ..autopilot.routine import (  # noqa: F401
    ALREADY_RUNNING,
    BUSY,
    NO_BUDGET,
    NOT_BUILT,
    NOT_BUILT_LINE,
    NOT_READY,
    STARTED,
    UNKNOWN,
    Routine,
    RoutineJob,
)
from ..autopilot.summary import summary_for  # noqa: F401
from ..config import DEFAULT_DB_PATH
from ..tools import Tier  # noqa: F401
from . import Skill, SkillContext, env_bool, env_str  # noqa: F401
from .autopilot_checker import AutopilotCheckerMixin, _log_failure  # noqa: F401
from .autopilot_match import AutopilotMatchMixin
from .autopilot_oks import AutopilotOksMixin
from .autopilot_phrases import (  # noqa: F401
    _CHECKS,
    _COUNTS,
    _DAY,
    _DOING,
    _DROP,
    _FILLER,
    _IS_ON,
    _LATER,
    _LOOSE,
    _MINE,
    _MORE,
    _NAME,
    _NEWS_ON,
    _NICHE,
    _OFF,
    _OKS,
    _ON,
    _PLAN,
    _PLATFORM_NEWS,
    _PLATFORM_OFF,
    _PLATFORM_ON,
    _PLATFORMS_NEWS,
    _PLATFORMS_OFF,
    _PLATFORMS_RUN,
    _RUN,
    _SHORT,
    _SKIP,
    _SKIP_KEYS,
    _YES,
    APPROVED_LINES,
    CHECK_SECONDS,
    FOLLOW_UP_SECONDS,
    OKS_FILE,
    PLANS_DIR,
    SAID_AT_THE_PC,
    SAID_NOT_STARTED,
    SAID_PLATFORM_APPROVED,
    STATE_FILE,
)
from .autopilot_plan import AutopilotPlanMixin
from .autopilot_reports import AutopilotReportsMixin
from .autopilot_setup import AutopilotSetupMixin
from .autopilot_spoken import (  # noqa: F401
    _capital,
    _plain,
    _yes_words,
    paused_line,
    platform_key,
    results_line,
    spoken_clock,
    spoken_when,
    unpaused_line,
)
from .autopilot_status import AutopilotStatusMixin

log = logging.getLogger(__name__)

NOTIFY_TIMEOUT = 20.0  # seconds a note may take (voice at the PC, then a push) before it is given up


class AutopilotSkill(AutopilotSetupMixin, AutopilotMatchMixin, AutopilotStatusMixin, AutopilotOksMixin,
                     AutopilotPlanMixin, AutopilotReportsMixin, AutopilotCheckerMixin, Skill):
    name = "autopilot"
    needs_speaker = True  # a yes from the phone can't approve an item whose skill says "at the PC only"

    def __init__(self) -> None:
        self.clock: Callable[[], datetime] = datetime.now  # a test swaps in a fake clock
        self.interval = CHECK_SECONDS
        self.from_env = False
        self._ctx = SkillContext()
        self.routine = Routine(default_jobs(), DEFAULT_DB_PATH.parent / STATE_FILE)
        self._task: asyncio.Task | None = None
        self.oks = OkQueue(DEFAULT_DB_PATH.parent / OKS_FILE)
        self._offered: tuple[int, datetime, int] | None = None  # the item read out last, when, and in which turn
        self._turn = 0  # counted by on_turn, so an answer only counts as the very next turn (G#418)
        self.plans = DEFAULT_DB_PATH.parent / PLANS_DIR
        self.plan_at = plan_at("")
        self.plan: DayPlan | None = None
        self._asked: tuple[str, dict[str, str], int] = ("", {}, 0)  # said before today's plan: day, skips, Shorts
        self.awake = StayAwake()  # the PC doesn't sleep while the autopilot is on (#978)
        self.niche_dir = niche_folder(None)
        self.platform_setting = ""  # ARVEX_PLATFORM_CHECKS
        self.platform_list = platforms.allowed("")
        self.platform_store = platforms.PlatformStore(platform_file(None))

    async def _notify(self, text: str, budget: str | None = None) -> None:
        """Send a note, but never wait more than NOTIFY_TIMEOUT: a hung push or voice call mustn't stop the
        checker loop, which also runs the jobs and the next reminders (G#410)."""
        notifier = self._ctx.notifier
        if notifier is None:
            log.warning("No notifier yet; an autopilot note was not sent.")
            return
        call = notifier.notify(text) if budget is None else notifier.notify(text, budget=budget)
        try:
            await asyncio.wait_for(call, NOTIFY_TIMEOUT)  # normal urgency: ARVEX_QUIET_HOURS holds it
        except asyncio.TimeoutError:
            log.warning("An autopilot note took longer than %.0f s and was given up", NOTIFY_TIMEOUT)

    async def niche_found(self) -> str:
        """"What did the niche scan find?": the fixed first line of the newest scan (#975), no call to Claude."""
        try:
            return await asyncio.to_thread(niche_latest_line, self.niche_dir, self.clock().date())
        except OSError as exc:
            log.warning("The niche scans could not be read (%s)", type(exc).__name__)
            return SAID_UNREADABLE
