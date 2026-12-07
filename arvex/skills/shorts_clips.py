"""Flow clips for an approved storyboard (#1109): "make the clips for the storyboard", "how many Flow credits are left",
"stop the clips", "how are the clips going", "how many credits did the last video use" (#1493).

ARVEX opens Google Flow in its own Chrome (signed in by Dilshan himself), makes one 8 second clip per shot, each one
starting from the last frame of the one before, and stops before the free daily credits (at most 50) run out. The
steps are fixed: no Claude call, no model in the loop (`youtube/flow.py` is the logic, `youtube/flow_driver.py` the
page).

- Nothing starts unless the storyboard is approved (`storyboard_approved`), and that is checked again before every clip.
- Before the first clip ARVEX reads the credits and the cost in Flow, pushes the plan to his phone, says it and waits
  for a spoken "go ahead" (the normal confirmer, so voice lock applies). No answer, or anything but a yes, spends
  nothing. Every run that spent credits ends with one push: each shot's real credits against the estimate.
- It never buys credits, changes the plan or presses anything on a payment dialog; it stops and says so.
- The chain runs as a background job, so ARVEX stays free to talk. "Stop the clips" ends it after the clip being
  made (its credits are spent already); the kill switch cancels the job at once.
- `ARVEX_FLOW=0` turns the skill off.

The lines and shared pieces live in `_shorts_clips_common.py`, the skill's methods in `_shorts_clips_status.py`,
`_shorts_clips_make.py` and `_shorts_clips_job.py` (#1746); everything is still importable from here.
"""

from __future__ import annotations

import asyncio
import logging
import re  # noqa: F401
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field  # noqa: F401
from datetime import datetime
from pathlib import Path

from ..config import PROJECT_ROOT
from ..jobs import TooManyJobs  # noqa: F401
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from ..youtube import channels, flow, preview, storyboard  # noqa: F401
from ..youtube.flow import ChainResult, ClipPlan, FlowError, LogUnreadable  # noqa: F401
from ..youtube.flow_driver import FlowDriver, PlaywrightFlowDriver
from ..youtube.plan import ShortFolder  # noqa: F401
from . import Skill, SkillContext, env_bool, env_int, env_str, strip_fillers  # noqa: F401
from ._shorts_clips_job import JobMixin
from ._shorts_clips_make import MakeMixin
from ._shorts_clips_status import StatusMixin
from .shorts_storyboard import SB_NONE  # noqa: F401

# Everything that moved is still importable from here; a grid, not one name a line, keeps the list short.
# isort: off
from ._shorts_clips_common import (  # noqa: F401
    _CREDITS, _EXTRA, _LAST, _MAKE, _PROGRESS, _STOP, CL_ACK, CL_ALL_DONE, CL_BOARD_CHANGED, CL_BREAKDOWN, CL_BUSY,
    CL_CAP_REACHED, CL_CHAIN_BROKEN, CL_CLIP_FAILED, CL_CLIP_TIMEOUT, CL_COST_JUMPED, CL_COST_UNREAD, CL_CREDITS,
    CL_CREDITS_RUNNING, CL_CREDITS_UNREAD, CL_DONE, CL_DONE_UNREAD, CL_FRAME_FAILED, CL_HUMAN_CHECK, CL_KILLED, CL_LAST,
    CL_LAST_NONE, CL_LAST_UNREAD, CL_LOG_UNREADABLE, CL_NO_JOBS, CL_NONE_FIT, CL_NOT_APPROVED, CL_NOT_RUNNING,
    CL_NOTHING_SPENT, CL_OFF, CL_PAGE_CHANGED, CL_PAID_DIALOG, CL_PLAN, CL_PLAN_PARTIAL, CL_PROGRESS, CL_SETTING_UP,
    CL_SIGNED_OUT, CL_STALE, CL_STARTED, CL_STOPPED, CL_STOPPING, CL_TALLY, CL_TALLY_BARE, CL_UNREACHABLE, PUSH_PLAN,
    PUSH_REPORT, STOP_LINES, ActiveRun, FlowClipsTool, _channel_name, _diff_said, _plain, _push_topic, _shot_note,
)
# isort: on

log = logging.getLogger(__name__)

PUSH_TIMEOUT = 10.0  # the plan push never holds up the question for long

Factory = Callable[[], FlowDriver]


class ClipsSkill(StatusMixin, MakeMixin, JobMixin, Skill):
    name = "shorts_clips"
    needs_speaker = True  # "make the clips" goes through the voice lock
    order = 96  # after the storyboard commands (95), before youtube_options (100)

    def __init__(self, root: Path | None = None, factory: Factory | None = None,
                 now: Callable[[], datetime] = datetime.now, runner: flow.Runner = flow.run_ffmpeg) -> None:
        self.root = root
        self._factory = factory
        self._now = now
        self._runner = runner
        self.cap = flow.MAX_DAILY
        self.max_cost = flow.DEFAULT_COST
        self.model = "lite"
        self.phone_host = ""
        self.active: ActiveRun | None = None
        self._setting_up = False  # from "make the clips" until the job starts: the question can take 30 s
        self.final: str | None = None  # how the last run ended, said when he asks how the clips are going
        self._driver: FlowDriver | None = None
        self._ctx: SkillContext | None = None
        self._tasks: set[asyncio.Task] = set()

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_FLOW", True):
            log.info("Flow clips are off (ARVEX_FLOW=0)")
            return False
        if self._factory is None:
            if sys.platform != "win32":
                log.info("Flow clips need Windows")
                return False
            self._factory = self._live_driver
        if self.root is None:
            self.root = PROJECT_ROOT / (env_str("ARVEX_YOUTUBE_DIR", "") or "data/youtube")
        self.cap = flow.daily_cap(env_int("ARVEX_FLOW_DAILY_CREDITS", flow.MAX_DAILY))
        self.max_cost = max(1, env_int("ARVEX_FLOW_CLIP_COST", flow.DEFAULT_COST))
        self.model = "lite"
        self.phone_host = env_str("ARVEX_PHONE_HOST", "")
        self._ctx = ctx
        return True

    def _live_driver(self) -> FlowDriver:
        from ..browser.chrome import DEFAULT_PROFILE, Chrome
        from ..browser.session import PlaywrightConnector

        profile = Path(env_str("ARVEX_CHROME_DIR", "").strip() or DEFAULT_PROFILE)
        port = env_int("ARVEX_CHROME_PORT", 0)
        inner = PlaywrightConnector(Chrome(profile, port if 0 <= port <= 65535 else 0))
        tab: list = []

        async def connect():
            """A tab of its own for Flow, so a form the browser skill filled in the first tab is left alone."""
            context, page = await inner()
            if tab and not tab[0].is_closed():
                return context, tab[0]
            tab[:] = [await context.new_page()]
            return context, tab[0]

        return PlaywrightFlowDriver(connect)

    @property
    def shorts_root(self) -> Path:
        assert self.root is not None
        return self.root / "shorts"

    async def close(self) -> None:
        if self.active is not None:
            self.active.stop.set()
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    # --- matching ---

    def tier_for(self, request: tuple) -> Tier:
        return Tier.CONFIRM if request[0] in ("make", "credits") else Tier.SAFE  # they open Flow in his Chrome

    def match(self, text: str) -> tuple | None:
        t = _plain(text)
        if _MAKE.fullmatch(t):
            return ("make",)
        if _LAST.fullmatch(t):
            return ("last",)
        if _CREDITS.fullmatch(t):
            return ("credits",)
        if _STOP.fullmatch(t):
            return ("stop",)
        if _PROGRESS.fullmatch(t):
            return ("progress",)
        return None

    async def run(self, ctx: SkillContext, request: tuple) -> AsyncIterator[str] | str:
        kind = request[0]
        if kind == "stop":
            if self.active is None:
                return CL_NOT_RUNNING
            self.active.stop.set()
            return CL_STOPPING
        if kind == "progress":
            return await asyncio.to_thread(self._progress)
        if kind == "credits":
            return self._credits()
        if kind == "last":
            return await asyncio.to_thread(self._last)
        return self._make(ctx)

    # --- "make the clips": the plan push (kept here: tests patch PUSH_TIMEOUT on this module) ---

    async def _push_plan(self, text: str) -> None:
        """The plan on his phone before the question. A push that fails or hangs is logged, never in the way."""
        notifier = getattr(self._ctx, "notifier", None)
        if notifier is None:
            return
        try:
            await asyncio.wait_for(notifier.notify(text), PUSH_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - a timeout too: the question is asked anyway
            log.warning("The Flow plan push failed (%s)", type(exc).__name__)
