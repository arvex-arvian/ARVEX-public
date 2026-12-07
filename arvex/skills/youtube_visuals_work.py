"""Making the clips, recording a line and the edit step for a YouTube Short (#844, #974).

Moved out of `youtube_visuals.py` (#1752) as a mixin of `YoutubeVisualsSkill`, which sets `_stop` and `_recording`
and has `maker_for`. It is not a `Skill` itself, so skill discovery never finds it.
"""

from __future__ import annotations

import asyncio
import logging

from ..youtube.edit import SAID_FAILED, EditError, EditResult, make_short
from ..youtube.ffmpeg import FfmpegError
from ..youtube.plan import ShortFolder
from ..youtube.visuals import Report, VisualsMaker
from . import SkillContext
from .youtube_visuals_words import spoken_report

log = logging.getLogger(__name__)

ANNOUNCE_TIMEOUT = 20.0
WORKING_AFTER = 5.0


class YoutubeVisualsWork:
    async def _make(self, ctx: SkillContext, maker: VisualsMaker) -> str:
        working = asyncio.create_task(self._working(ctx))
        try:
            return spoken_report(await maker.make_all())
        finally:
            working.cancel()

    async def _edit(self, ctx: SkillContext, folder: ShortFolder) -> str:
        working = asyncio.create_task(self._working(ctx))
        try:
            result = await self.edit(folder)
        except EditError as exc:
            return str(exc)
        except (FfmpegError, OSError) as exc:
            log.warning("The Short edit failed: %s", type(exc).__name__)
            return SAID_FAILED
        finally:
            working.cancel()
        said = f"The Short is ready: {round(result.seconds)} seconds from {result.clips} clips."
        return " ".join([said, *result.notes])

    async def edit(self, folder: ShortFolder):
        """The real ffmpeg edit. Tests replace this with a fake."""
        return await make_short(folder)

    async def build_short(self, folder: ShortFolder) -> tuple[Report, EditResult]:
        """The autopilot's Short (#974): every clip, then `short.mp4`, with nothing spoken. Nobody is there to
        say "record line 2", so a screen line becomes a title card (saved in plan.json, so "use the screen for
        line 2" and "record line 2" still swap it back). Raises EditError when the video can't be made from
        what is there, FfmpegError or OSError when ffmpeg or a file fails."""
        maker = self.maker_for(folder)

        def no_screen() -> None:
            for shot in maker.shots():
                if shot.kind == "screen" and not folder.clip(shot.n, "screen").is_file():
                    maker.set_source(shot.n, "title")

        await asyncio.to_thread(no_screen)
        report = await maker.make_all()
        if report.failed:
            log.info("Autopilot Short: %d clip(s) didn't work; editing with the rest.", len(report.failed))
        return report, await self.edit(folder)

    async def _working(self, ctx: SkillContext) -> None:
        await asyncio.sleep(WORKING_AFTER)
        await self._announce(ctx, "Working on it.")

    async def _record(self, ctx: SkillContext, maker: VisualsMaker, n: int) -> str:
        if self._recording:
            return "I'm already recording."
        self._stop = asyncio.Event()
        self._recording = True
        try:
            return await maker.record_line(n, self._stop, lambda line: self._said(ctx, line))
        finally:
            self._recording = False

    async def _said(self, ctx: SkillContext, line: str) -> None:
        if not await self._announce(ctx, line):
            raise OSError("couldn't say it out loud")  # no spoken warning, no recording

    async def _announce(self, ctx: SkillContext, line: str) -> bool:
        """Speak `line` in order with the reply and wait until it has played."""
        speak = getattr(ctx.assistant, "_speak_inline", None)
        if speak is None:
            return False
        done: asyncio.Future = asyncio.get_running_loop().create_future()
        try:
            speak(line, done)
            return bool(await asyncio.wait_for(asyncio.shield(done), ANNOUNCE_TIMEOUT))
        except Exception as exc:  # a timeout too; CancelledError still passes through
            log.warning("Couldn't announce %r: %s", line, type(exc).__name__)
            return False
