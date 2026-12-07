"""The autopilot's video jobs (#974): the Short, the character videos, the weekly Shorts and the Sunday Short.

Each one ends in the final-OK queue: nothing here uploads or posts. Moved out of `jobs.py` (#1735). `ask_ok` is
read from `jobs` when a job runs, where tests patch it.
"""

from __future__ import annotations

import asyncio
import logging

from ..youtube.cut import CutError
from ..youtube.edit import EditError
from ..youtube.ffmpeg import FfmpegError
from ..youtube.plan import ShortFolder
from ..youtube.upload import OK_REF
from ..youtube.voiceover import VoiceoverFailed
from . import jobs as _jobs
from .job_base import AdapterBase, _guard
from .job_settings import BYTE_HAS_TWO, WEEKLY_SHORTS_KEY

log = logging.getLogger(__name__)


class VideoJobs(AdapterBase):
    async def short(self) -> str:
        return await _guard("short", self._short)

    async def character_short(self) -> str:
        return await _guard("character_short", self._character_short)

    async def weekly_shorts(self) -> str:
        return await _guard(WEEKLY_SHORTS_KEY, self._weekly_shorts)

    async def nova_long_cut(self) -> str:
        return await _guard("nova_long_cut", self._nova_long_cut)

    async def daily_short(self) -> str:
        """The next of today's two daily Shorts (#1850), made by `skills/daily_shorts.py`. Off: nothing made."""
        return await _guard("daily_short", self._daily_short)

    async def _daily_short(self) -> str:
        ctx = self._ctx()
        return await self._skill(ctx, "daily_shorts", "daily Shorts").make_next(ctx)

    async def _short(self) -> str:
        ctx = self._ctx()
        daily = next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == "daily_shorts"), None)
        if daily is not None and (on := await daily.current()) is not None:  # so the OK queue doesn't double (#1850)
            return f"daily Shorts are on for {on.name}, so no extra Short"
        ideas = self._skill(ctx, "youtube_ideas", "Short ideas")
        shorts = self._skill(ctx, "shorts", "Short scripts")
        idea = await ideas.take_idea(ctx)
        if idea is None:
            return "no new Short idea"
        script = await shorts.write_quietly(ctx, idea.title)
        try:
            await ideas.mark_made(idea.id)
        except OSError as exc:
            log.warning("The Short idea could not be marked made (%s)", type(exc).__name__)
        try:
            voice = await shorts.voice_latest(ctx)
        except VoiceoverFailed as exc:
            log.warning("Autopilot: the Short's voiceover failed (%s); the script is kept.", exc)
            return f"Short script saved, {script.words()} words; voiceover failed"
        voiced = f"Short script and voiceover saved, {script.words()} words, {round(voice.seconds)} s"
        visuals = next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == "youtube_visuals"), None)
        if visuals is None:
            log.info("Autopilot: Short visuals are off; the script and voiceover are kept.")
            return voiced
        folder = ShortFolder(voice.path.parent)
        try:
            _report, video = await visuals.build_short(folder)
        except EditError as exc:
            log.warning("Autopilot: the Short's video wasn't made (%s); the script and voiceover are kept.", exc)
            return f"{voiced}; video not made"
        except (FfmpegError, OSError) as exc:
            log.warning("Autopilot: the Short's edit failed (%s); the script and voiceover are kept.",
                        type(exc).__name__)
            return f"{voiced}; video not made"
        await _jobs.ask_ok("upload", f"the new Short, {idea.title}", ref=OK_REF + folder.path.name)
        return f"Short made, {round(video.seconds)} s, waiting for your review"

    async def _character_short(self) -> str:
        """The AI character's videos for this week (#933). Makes nothing while ARVEX_CHARACTER_CHANNEL is off."""
        ctx = self._ctx()
        channel = self._skill(ctx, "character_channel", "the character channel")
        if not channel.on:
            return "the character channel is off"
        weekly = next((s for s in getattr(ctx.assistant, "skills", None) or [] if s.name == "weekly_shorts"), None)
        # The weekly free Shorts already cover Byte (#1113).
        if weekly is not None and await asyncio.to_thread(weekly.byte_has_its_two):
            return BYTE_HAS_TWO
        return (await channel.make_batch(ctx)).line(channel.profile.name)

    async def _weekly_shorts(self) -> str:
        """This week's free-template Shorts for Nova, Byte and Revo (#1113). Makes nothing while off."""
        ctx = self._ctx()
        weekly = self._skill(ctx, "weekly_shorts", "the weekly Shorts")
        if not weekly.on:
            return "weekly Shorts are off"
        return (await weekly.make_batch(ctx)).line()

    async def _nova_long_cut(self) -> str:
        """Sunday 9 AM (#1115): one Short cut from this week's long Nova video, waiting in the final-OK queue as
        "upload the new Short". Nothing is uploaded or posted. A week with no long video, a video that already has its
        Short, a pick Claude couldn't make clean and the switch being off are results, not failures."""
        ctx = self._ctx()
        cutter = self._skill(ctx, "nova_cut", "the Sunday Short")
        if not await cutter.enabled():
            return "the Sunday Short is off"
        try:
            result = await cutter.cut_and_queue(ctx)
        except CutError as exc:
            return f"no Short cut: {exc}"
        if result is None:
            return "no long Nova video this week"
        if result.skipped:
            return "this week's Short was already cut"
        return f"Short cut, {round(result.seconds)} s, waiting for your review"
