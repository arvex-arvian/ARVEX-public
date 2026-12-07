"""The weekly free Shorts batch (#1113): "make this week's Shorts", "what Shorts are ready?".

Once a week (Monday 7 AM, with Tuesday and Wednesday to finish what didn't fit) the autopilot's `weekly_shorts` job
calls `make_batch`: two Shorts for each of Nova, Byte and Revo, six in all, from the free templates. One Claude
call plans the week's topics, each with one real tip and its source. Then for every Short: the script (a joke and
that tip, checked; one retry, then it is skipped), the voiceover and the edit, all with the free pieces that exist
already (Edge voice, stock clips, ffmpeg). No Veo and no paid video call is made anywhere in here, and the Claude
calls are logged against the WORK budget.

Each Short waits in the Shorts folder for its preview page and Dilshan's OK like any other: the review, its
fingerprint and the upload gate (private, `publishAt`, the AI label) are the existing ones, and nothing here uploads
or posts. One summary push says how many are ready. The week's plan is `data/youtube/shorts-weeks/<monday>.json`
(`arvex/youtube/week.py`), saved after every Short, so a rerun finishes what is missing and a full week makes
nothing. Off by default: ARVEX_WEEKLY_SHORTS=1 turns it on. While it is on, the Saturday character batch makes
nothing for Byte once Byte has this week's two.

The two voice commands are answered from local files, with no call to Claude.

Split into small modules (#1747): the lines and prompts are in `_weekly_shorts_text`, the voice commands in
`_weekly_shorts_voice`, the batch's steps in `_weekly_shorts_batch` and one Short in `_weekly_shorts_one`. Every
name that moved is imported back here. `make_batch` stays here, so a test patching `HARD_STOP` reaches it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from ..autopilot.routine import RUN_TIMEOUT
from ..config import PROJECT_ROOT
from ..youtube import styles, week
from . import Skill, SkillContext, env_bool, env_str
from ._weekly_shorts_batch import BatchSteps
from ._weekly_shorts_one import OneShort
from ._weekly_shorts_text import (  # noqa: F401
    _FILLER,
    _FOCUS,
    _MAKE,
    _ORDINAL,
    _STAGE,
    _STATUS,
    _TONE,
    _WEEK,
    _WORDS,
    ATTEMPTS,
    DONE_ALL,
    DONE_ALREADY,
    DONE_MANY,
    DONE_NO_FFMPEG,
    DONE_SOME,
    DONE_TIME,
    DONE_UNREACHABLE,
    JOKE_WORDS,
    PLAN_SYSTEM,
    PLAN_USER,
    PUSH_BODY,
    PUSH_BUDGET,
    PUSH_TITLE,
    SAID_ALL,
    SAID_CANT_START,
    SAID_FULL,
    SAID_MAKING,
    SAID_NONE_YET,
    SAID_OFF,
    SAID_RESUME,
    SAID_RETRY,
    SAID_RUNNING,
    SAID_SO_FAR,
    SAID_STILL_MAKING,
    SHORT_EXTRA,
    TIP_CHARS,
    BatchResult,
    Draft,
    _clean,
    _count,
    _plain,
    _said_day,
    failure_text,
    status_line,
)
from ._weekly_shorts_voice import VoiceCommands

log = logging.getLogger(__name__)

BATCH_SECONDS = 480.0  # no new Short starts after this
HARD_STOP = RUN_TIMEOUT - 30.0  # a Short still being made then is cut short, before the routine fails the job


class WeeklyShortsSkill(VoiceCommands, BatchSteps, OneShort, Skill):
    name = "weekly_shorts"

    def __init__(self, root: Path | None = None, draft: Draft | None = None,
                 clock: Callable[[], datetime] = datetime.now, monotonic: Callable[[], float] = time.monotonic,
                 library: Path = styles.LIBRARY) -> None:
        self.root = root
        self._draft = draft
        self.clock = clock
        self.monotonic = monotonic
        self.library = library
        self.on = False
        self._batch = asyncio.Lock()

    def setup(self, ctx: SkillContext) -> bool:
        raw = env_str("ARVEX_YOUTUBE_DIR", "")
        self.root = self.root or PROJECT_ROOT / (raw or "data/youtube")
        self.on = env_bool("ARVEX_WEEKLY_SHORTS", False)
        if self.on:
            log.info("The weekly Shorts batch is on (ARVEX_WEEKLY_SHORTS).")
        return True

    @property
    def shorts_root(self) -> Path:
        assert self.root is not None, "setup() first"
        return self.root / "shorts"

    def match(self, text: str) -> tuple[str, str] | None:
        t = _plain(text)
        if _MAKE.fullmatch(t):
            return ("make", "")
        if _STATUS.fullmatch(t):
            return ("status", "")
        return None

    async def run(self, ctx: SkillContext, request: tuple[str, str]) -> str:
        if request[0] == "make":
            return await self._make(ctx)
        return await self._status(ctx)

    @staticmethod
    def _autopilot(ctx: SkillContext) -> Any:
        assistant = getattr(ctx, "assistant", None)
        return next((s for s in getattr(assistant, "skills", None) or [] if s.name == "autopilot"), None)

    @staticmethod
    def _skill(ctx: SkillContext, name: str) -> Any:
        return next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == name), None)

    # -- the batch

    async def make_batch(self, ctx: SkillContext) -> BatchResult:
        """This week's Shorts, one at a time. A full week makes nothing. No new Short starts after BATCH_SECONDS,
        and one still being made at HARD_STOP is cut short; what was made so far is kept."""
        async with self._batch:
            today = week.week_of(self.clock())
            plan = await asyncio.to_thread(week.load, self.shorts_root, today)
            result = BatchResult(total=len(plan.items))
            if plan.full():
                result.made, result.already = plan.made(), True
                await self._push_ready(ctx, plan)  # Shorts a run that was killed never announced
                return result
            start = self.monotonic()
            draft = self._draft or self._client_draft(ctx)
            library = await asyncio.to_thread(styles.load, self.library)
            if not plan.items:
                plan = week.new_plan(today, library)
            try:
                if any(not i.topic for i in plan.items if i.status != week.MADE):
                    if not await self._plan_topics(draft, plan):
                        result.unreachable = True
                        result.total = len(plan.items)
                        return result
                result.total = len(plan.items)
                templates = {t.id: t for t in library}
                shorts, visuals = self._skill(ctx, "shorts"), self._skill(ctx, "youtube_visuals")
                for item in plan.items:
                    if item.status == week.MADE or item.tries >= week.MAX_TRIES:
                        continue  # made, or given up on after MAX_TRIES runs: it stays named in the result
                    now = self.monotonic()
                    if now >= start + BATCH_SECONDS:
                        result.out_of_time = True
                        break
                    item.reason = ""
                    await self._run_one(ctx, shorts, visuals, item, templates.get(item.template), plan, result,
                                        start + HARD_STOP - now)
                    await self._save(plan)
                    if result.out_of_time:
                        break
                result.made = plan.made()
                result.failed = [i for i in plan.items
                                 if i.status in (week.SKIPPED, week.FAILED) and i.reason != "time"]
                return result
            finally:  # also when the routine's own time limit cancels the batch: what was made is announced
                await asyncio.shield(self._push_ready(ctx, plan))
