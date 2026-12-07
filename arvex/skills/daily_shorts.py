"""Daily Shorts (#1850): "two Shorts a day for Nova", "stop the daily Shorts", "how are the daily Shorts going?".

While it is on, the autopilot's `daily_short_1` and `daily_short_2` jobs (7:30 and 8:30 AM) each call `make_next`,
which makes the next missing one of today's two Shorts for that one channel through the free path that already
exists: a Short idea, its script (`shorts.write_draft`), the voiceover, the clips and the edit
(`youtube_visuals.build_short`). No Veo or Flow call is made anywhere in here. Each Short ends in the final-OK queue
as "upload the new Short", like the autopilot's other Shorts: nothing here uploads or posts.

"Skip the Short today" skips both, and more than BUSY_OKS items waiting for Dilshan's OK holds both back (the
planner's rule). The channel is kept in `data/autopilot/daily-shorts.json` (`autopilot/daily_state.py`), so a
restart keeps it. Off by default: ARVEX_DAILY_SHORTS=1 adds the two jobs and lets the voice commands switch it.
The voice commands are answered from local files, with no call to Claude.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from ..autopilot import daily_state
from ..autopilot import jobs as autopilot_jobs
from ..autopilot.planner import BUSY_OKS
from ..autopilot.routine import NotBuiltYet
from ..config import DEFAULT_DB_PATH
from ..youtube import channels, slots
from ..youtube.edit import EditError
from ..youtube.ffmpeg import FfmpegError
from ..youtube.plan import ShortFolder
from ..youtube.upload import OK_REF
from ..youtube.voiceover import VoiceoverFailed
from . import Skill, SkillContext, env_bool
from . import _daily_shorts_words as w
from ._short_slots_time import clock

log = logging.getLogger(__name__)


class DailyShortsSkill(Skill):
    name = "daily_shorts"

    def __init__(self, path: Path | None = None, clock: Callable[[], datetime] = datetime.now) -> None:
        self.path = path  # data/autopilot/daily-shorts.json
        self.clock = clock
        self.on = False  # ARVEX_DAILY_SHORTS
        self._making = asyncio.Lock()

    def setup(self, ctx: SkillContext) -> bool:
        data = Path(getattr(ctx.settings, "db_path", None) or DEFAULT_DB_PATH).parent
        self.path = self.path or data / daily_state.FILE
        self.on = env_bool(daily_state.SETTING, False)
        if self.on:
            log.info("Daily Shorts can be switched on by voice (ARVEX_DAILY_SHORTS).")
        return True

    def match(self, text: str) -> tuple[str, str] | None:
        return w.heard(text)

    async def run(self, ctx: SkillContext, request: tuple[str, str]) -> str:
        if not self.on:
            return w.SAID_DISABLED
        assert self.path is not None, "setup() first"
        current = channels.by_id(await asyncio.to_thread(daily_state.load, self.path))
        kind, said = request
        if kind == "status":
            return await self._status(ctx, current)
        wanted = None
        if kind == "on":
            wanted = channels.find(said)
            if wanted is None:
                return w.SAID_UNKNOWN
            if wanted == current:
                return w.SAID_SAME.format(name=wanted.name)
        elif current is None:
            return w.SAID_WAS_OFF
        try:
            await asyncio.to_thread(daily_state.save, self.path, wanted.id if wanted else None)
        except OSError as exc:
            log.warning("The daily Shorts setting could not be saved (%s)", type(exc).__name__)
            return w.SAID_SAVE_FAILED
        if wanted is None:
            return w.SAID_OFF
        if current is not None:
            return w.SAID_SWITCHED.format(old=current.name, new=wanted.name)
        return w.SAID_ON.format(name=wanted.name)

    async def _status(self, ctx: SkillContext, current: channels.Channel | None) -> str:
        if current is None:
            return w.SAID_OFF
        shorts = _skill(ctx, "shorts")
        root = getattr(shorts, "shorts_root", None)
        made, names, settings = 0, set(), slots.ShortsSettings()
        if root is not None:
            made = await asyncio.to_thread(daily_state.made_today, root, current.id, self.clock().date())
            names = {p.name for p in await asyncio.to_thread(daily_state.folders, root, current.id)}
            settings = await asyncio.to_thread(slots.load, root)
        queue = autopilot_jobs.QUEUE
        waiting = sum(1 for i in (queue.waiting() if queue is not None else [])
                      if i.kind == "upload" and i.ref.removeprefix(OK_REF) in names)
        a, b = (clock(settings.slot(f"{current.id}:{letter}")) for letter in "AB")
        return w.SAID_STATUS.format(name=current.name, made=made, waiting=waiting, a=a, b=b)

    async def current(self) -> channels.Channel | None:
        """The daily channel while the mode is on, else None (switched off in settings, off by voice, or no setup)."""
        if not self.on or self.path is None:
            return None
        return channels.by_id(await asyncio.to_thread(daily_state.load, self.path))

    async def make_next(self, ctx: SkillContext) -> str:
        """The next missing one of today's daily Shorts, from idea to the final-OK queue, or a reason line.
        Never uploads. Raises NotBuiltYet when a Short skill is off, and what the script step raises."""
        assert self.path is not None, "setup() first"
        channel = channels.by_id(await asyncio.to_thread(daily_state.load, self.path))
        if not self.on or channel is None:
            return w.LINE_OFF
        autopilot = _skill(ctx, "autopilot")
        allows = getattr(autopilot, "_plan_allows", None)
        if callable(allows) and not allows("short"):
            return w.LINE_SKIPPED  # "skip the Short today" skips both daily Shorts
        queue = autopilot_jobs.QUEUE
        waiting = len(queue.waiting()) if queue is not None else 0
        if waiting > BUSY_OKS:
            return w.LINE_BUSY.format(n=waiting)
        ideas, shorts, visuals = (_need(ctx, n) for n in ("youtube_ideas", "shorts", "youtube_visuals"))
        async with self._making:
            today = self.clock().date()
            made = await asyncio.to_thread(daily_state.made_today, shorts.shorts_root, channel.id, today)
            if made >= daily_state.PER_DAY:
                return w.LINE_DONE
            idea = await ideas.take_idea(ctx)
            if idea is None:
                return w.LINE_NO_IDEA
            folder, _script = await shorts.write_draft(ctx, idea.title, channel=channel)
            try:
                await ideas.mark_made(idea.id)
            except OSError as exc:
                log.warning("The Short idea could not be marked made (%s)", type(exc).__name__)
            try:
                await shorts.voice_latest(ctx, folder)
            except (VoiceoverFailed, FfmpegError, OSError) as exc:
                log.warning("Daily Shorts: the voiceover failed (%s); the script is kept.", type(exc).__name__)
                return w.LINE_NO_VOICE
            try:
                await visuals.build_short(ShortFolder(folder))
                await asyncio.to_thread(daily_state.mark, folder, channel.id, today)
            except (EditError, FfmpegError, OSError) as exc:
                log.warning("Daily Shorts: the video wasn't made (%s); the script and voiceover are kept.",
                            type(exc).__name__)
                return w.LINE_NO_VIDEO
            await asyncio.shield(autopilot_jobs.ask_ok("upload", f"the new {channel.name} Short, {idea.title}",
                                                       ref=OK_REF + folder.name))
            return w.LINE_MADE.format(name=channel.name, n=made + 1)


def _skill(ctx: SkillContext, name: str) -> Any:
    return next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == name), None)


def _need(ctx: SkillContext, name: str) -> Any:
    found = _skill(ctx, name)
    if found is None:
        raise NotBuiltYet(f"the {name.replace('_', ' ')} skill is off")
    return found
