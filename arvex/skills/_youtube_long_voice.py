"""Nova's long video: setup, the phrases it answers and the job's wrapper, as a mixin of `YoutubeLongSkill`. Split
from youtube_long.py (#1747)."""

from __future__ import annotations

import asyncio
import logging

from ..jobs import JobManager
from ..youtube.voiceover import DEFAULT_VOICE
from . import Session, SkillContext, env_bool, env_str
from ._youtube_long_files import Parts, chapters_line, latest_long, long_root
from ._youtube_long_review import LongReviewSession
from ._youtube_long_text import _CHAPTERS, _MAKE, _REVIEW, _STATUS, MAX_TOPIC_WORDS, SAID_NO_LONG, _plain

log = logging.getLogger("arvex.skills.youtube_long")  # one logger name for the skill, as before (#1747)


class _VoiceMixin:
    """`setup`, `match`, `session`, `run` and `_pipeline` of `YoutubeLongSkill`."""

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_YOUTUBE_LONG", True):
            return False
        if not self._own_root:
            self.root = long_root()
        self.phone_host = env_str("ARVEX_PHONE_HOST", "")
        self.voice = env_str("ARVEX_YOUTUBE_VOICE", "") or DEFAULT_VOICE
        self._hub = ctx.hub
        return True

    # --- matching: local only, nothing slow ---

    def match(self, text: str):
        if not self.enabled:
            return None
        t = _plain(text)
        found = _MAKE.fullmatch(t)
        if found:
            topic = found.group("topic").strip()
            return ("make", topic) if 1 <= len(topic.split()) <= MAX_TOPIC_WORDS else None
        if _STATUS.fullmatch(t):
            return ("status", "")
        if _CHAPTERS.fullmatch(t):
            return ("chapters", "")
        return None

    def session(self, ctx: SkillContext, request: str) -> Session | None:
        if not self.enabled or not _REVIEW.fullmatch(_plain(request)):
            return None
        return LongReviewSession(self.root, ctx.hub or self._hub)

    # --- answering ---

    async def run(self, ctx: SkillContext, request):
        kind, topic = request
        self._ctx = ctx
        if kind == "chapters":
            found = await asyncio.to_thread(latest_long, self.root)
            return SAID_NO_LONG if found is None else await asyncio.to_thread(chapters_line, found)
        if kind == "status":
            return self.status_line(ctx)
        return await self._start(ctx, topic)

    async def _pipeline(self, topic: str, parts: Parts, jobs: JobManager, job_id: str, ctx: SkillContext) -> None:
        job = jobs.get(job_id)

        def progress(line: str) -> None:
            if job is not None:
                job.add_line(line)

        try:
            await self._build(topic, parts, progress, ctx)
        except OSError as exc:  # the other errors carry plain words of their own, which the job tail shows
            log.warning("Long video: a file couldn't be written (%s)", type(exc).__name__)
            raise RuntimeError("a file couldn't be written on the PC") from None
