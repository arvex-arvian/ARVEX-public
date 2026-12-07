"""The weekly Shorts' voice commands and the autopilot's guard (split from weekly_shorts.py, #1747)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime

from ..autopilot.jobs import WEEKLY_SHORTS_KEY as KEY
from ..autopilot.routine import ALREADY_RUNNING, STARTED
from ..youtube import slots, week
from ..youtube.plan import ShortFolder
from ..youtube.review import Review
from ..youtube.upload import UPLOADED
from . import SkillContext
from ._weekly_shorts_text import (
    _WORDS,
    SAID_CANT_START,
    SAID_FULL,
    SAID_MAKING,
    SAID_OFF,
    SAID_RESUME,
    SAID_RUNNING,
    SAID_STILL_MAKING,
    status_line,
)


class VoiceCommands:
    """Mixed into `WeeklyShortsSkill`: "make this week's Shorts", "what Shorts are ready?" (no Claude)."""

    # -- what the autopilot asks

    def made_for(self, channel_id: str) -> int:
        """Shorts of `channel_id` already made in this week's plan (for the Saturday character batch's guard)."""
        return week.made_count(self.shorts_root, week.week_of(self.clock()), channel_id)

    def byte_has_its_two(self) -> bool:
        return self.on and self.made_for("byte") >= week.PER_CHANNEL

    # -- the voice commands (no Claude)

    async def _make(self, ctx: SkillContext) -> str:
        if not self.on:
            return SAID_OFF
        auto = self._autopilot(ctx)
        if auto is None:
            return SAID_CANT_START
        plan = await asyncio.to_thread(week.load, self.shorts_root, week.week_of(self.clock()))
        if plan.full():
            return SAID_FULL
        said = SAID_RESUME.format(made=_WORDS[plan.made()].capitalize(), left=_WORDS[len(plan.items) - plan.made()]) \
            if plan.made() else SAID_MAKING
        outcome = await auto.routine.run_now(KEY)
        if outcome == STARTED:
            return said
        if outcome == ALREADY_RUNNING:
            return SAID_RUNNING
        return auto.outcome_line(KEY, outcome)

    async def _status(self, ctx: SkillContext) -> str:
        plan = await asyncio.to_thread(week.load, self.shorts_root, week.week_of(self.clock()))
        auto = self._autopilot(ctx)
        running = auto.routine.running() if auto is not None else None
        if running is not None and running.key == KEY:
            return SAID_STILL_MAKING.format(made=_WORDS[plan.made()])
        states = await asyncio.to_thread(self._states, plan)
        return status_line(plan, states)

    def _states(self, plan: week.WeekPlan) -> dict[int, tuple[str, datetime | None]]:
        """For each made item (by index): "waiting" for the OK, "approved", or "scheduled" with its publish time."""
        found: dict[int, tuple[str, datetime | None]] = {}
        for n, item in enumerate(plan.items):
            if item.status != week.MADE or not item.folder:
                continue
            folder = self.shorts_root / item.folder
            try:
                record = json.loads((folder / UPLOADED).read_text(encoding="utf-8"))
                at = datetime.fromisoformat(record["publish_at"])
                try:
                    at = at.astimezone(slots.zone())
                except slots.SlotError:
                    pass
                found[n] = ("scheduled", at)
                continue
            except (OSError, ValueError, KeyError, TypeError):
                pass
            found[n] = ("approved" if Review(ShortFolder(folder)).approved() else "waiting", None)
        return found
