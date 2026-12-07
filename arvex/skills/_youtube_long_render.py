"""Nova's long video: waiting for idle, the scenes and the assembly, and the ready push, as a mixin of
`YoutubeLongSkill`. Split from youtube_long.py (#1747)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from ..hub import IDLE
from ..youtube import host, preview, scenes
from ..youtube.longedit import assemble, scene_name
from ..youtube.longvoice import TIMELINE, Timeline
from . import SkillContext
from ._youtube_long_files import Parts, newer
from ._youtube_long_text import FREE_STATES, IDLE_POLL, PUSH_TIMEOUT

log = logging.getLogger("arvex.skills.youtube_long")  # the name it logged under before the split (#1747)


class _RenderMixin:
    """`_idle`, `_render_and_assemble` and `_push` of `YoutubeLongSkill`."""

    async def _idle(self, ctx: SkillContext) -> None:
        """Wait until ARVEX is idle: a long render must never run over a conversation."""
        hub = ctx.hub or self._hub
        while hub is not None and getattr(hub, "state", IDLE) not in FREE_STATES:
            await self._sleep(IDLE_POLL)

    async def _render_and_assemble(self, folder: Path, script: dict, timeline: Timeline, parts: Parts,
                                   progress: Callable[[str], None], ctx: SkillContext) -> None:
        """The host overlay, one scene per chapter (a rerun skips the ones already made) and `long.mp4`."""
        timeline_path = folder / TIMELINE
        overlay = folder / host.HOST_DIR / host.HOST_LIST
        if not newer(overlay, folder / "voice.wav"):
            await asyncio.to_thread(parts.overlay, folder / "voice.wav", self.host_image, folder, timeline.seconds)
        total = len(timeline.chapters)
        for chapter in timeline.chapters:
            out = folder / scene_name(chapter.n)
            if newer(out, timeline_path):
                continue  # made after the timeline: a rerun skips it
            progress(f"rendering {chapter.n + 1}/{total}")
            await self._idle(ctx)
            await parts.renderer.render(chapter.kind, scenes.scene_data(script, chapter),
                                        scenes.plan_windows(chapter.seconds, chapter.reveals), chapter.seconds, out)
        progress("assembling")
        await self._idle(ctx)
        await assemble(folder, script, parts.runner)

    async def _push(self, parts: Parts, folder: Path, script: dict) -> None:
        """One push per video (shared record with the Shorts pushes): the topic and the link only."""
        if parts.notify is None:
            return
        try:
            fresh = await asyncio.to_thread(preview.claim_push, self.root, folder.name)
            if fresh:
                await asyncio.wait_for(parts.notify(preview.long_push_text(script, folder.name, self.phone_host)),
                                       PUSH_TIMEOUT)
        except Exception as exc:  # the video is made; a failed push never fails the job
            log.warning("The long video ready push failed (%s)", type(exc).__name__)
