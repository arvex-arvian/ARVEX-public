"""The banner skill's drawing job, preview page and notes (moved out of `youtube_banners.py`, #1751).

Nothing here changes a banner on YouTube: that stays in the skill itself, after Dilshan's spoken yes.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from pathlib import Path

from ..youtube import channels
from ..youtube.banners import BannerOption, family_photos, load_options
from . import Question, SkillContext
from ._youtube_banners_words import (
    CANCEL_SECONDS,
    SAID_ALREADY_MAKING,
    SAID_MAKING,
    SAID_NO_PHOTOS,
    SAID_NONE_YET,
    SAID_OPEN_IT,
    SAID_SHOWN,
)

log = logging.getLogger("arvex.skills.youtube_banners")


def _browser_open(url: str) -> None:
    os.startfile(url)  # type: ignore[attr-defined]  # Windows only


class BannerJobs:
    """The parts of `YoutubeBannersSkill` that only show, tell or tidy up."""

    root: Path
    opener: Callable[[str], None] | None
    monotonic: Callable[[], float]
    _pending: tuple[BannerOption, str, float] | None
    _dropped_at: float | None
    _question: Question | None
    _ctx: SkillContext | None
    _make_job: asyncio.Task | None
    _set_job: asyncio.Task | None

    def _waiting(self) -> bool:
        """A pick is waiting for its yes, or was dropped a moment ago (a bare "cancel" is still for it)."""
        recent = self._dropped_at is not None and self.monotonic() - self._dropped_at < CANCEL_SECONDS
        return self._pending is not None or recent

    def take_question(self, busy: bool = False) -> Question | None:
        question, self._question = self._question, None
        return question

    async def _make(self) -> str:
        if self._make_job is not None and not self._make_job.done():
            return SAID_ALREADY_MAKING
        photos = await asyncio.to_thread(family_photos, self.root)
        if not photos:
            log.info("Banners: the family folder is missing or empty")
            return SAID_NO_PHOTOS
        self._make_job = asyncio.create_task(self._make_all(photos), name="youtube-banners-make")
        self._make_job.add_done_callback(_log_failure)
        return SAID_MAKING

    async def _show(self, ctx: SkillContext) -> str:
        made = await asyncio.to_thread(lambda: any(load_options(c, self.root) for c in channels.CHANNELS))
        if not made:
            return SAID_NONE_YET
        settings = getattr(ctx, "settings", None)
        url = f"http://127.0.0.1:{getattr(settings, 'port', 8765)}/banners"
        if self.opener is None:
            return SAID_OPEN_IT.format(url=url)
        try:
            await asyncio.wait_for(asyncio.to_thread(self.opener, url), 10.0)
        except (OSError, asyncio.TimeoutError, TimeoutError) as exc:
            log.warning("Banners: the preview page didn't open (%s)", type(exc).__name__)
            return SAID_OPEN_IT.format(url=url)
        return SAID_SHOWN

    def _drop(self) -> None:
        self._pending, self._question, self._dropped_at = None, None, None

    def changing(self) -> bool:
        return self._set_job is not None and not self._set_job.done()

    async def _notify(self, line: str) -> None:
        notifier = getattr(self._ctx, "notifier", None)
        if notifier is None:
            log.warning("Banners: there's no notifier to say it's done")
            return
        try:
            await notifier.notify(line)
        except Exception as exc:
            log.warning("Banners: the note wasn't sent (%s)", type(exc).__name__)

    async def close(self) -> None:
        for job in (self._make_job, self._set_job):
            if job is not None and not job.done():
                job.cancel()
                try:
                    await job
                except (asyncio.CancelledError, Exception):
                    pass
        self._make_job = self._set_job = None


def _name(option: BannerOption) -> str:
    channel = channels.by_id(option.channel_id)
    return channel.name if channel else "The channel"


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("Banners: a background job failed (%s)", type(task.exception()).__name__)
