"""Nova's long video: starting the background job and the status answers, as a mixin of `YoutubeLongSkill`. Split
from youtube_long.py (#1747)."""

from __future__ import annotations

import asyncio

from ..jobs import FAILED, FINISHED, RUNNING, JobManager, TooManyJobs
from ..pause import ToolsPaused
from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from ..voices import ffmpeg_path
from ..youtube import scenes
from ..youtube.ffmpeg import run_ffmpeg
from ..youtube.longscript import SYSTEM
from ..youtube.voiceover import edge_voice
from . import SkillContext
from ._youtube_long_files import Parts, draft_count, resumable
from ._youtube_long_text import (
    _PROGRESS,
    _STAGE_NAMES,
    DRAFT_CAP,
    LABEL,
    MAX_TOKENS,
    PUSH_BUDGET,
    REJECTED_STAGE,
    SAID_BUSY_JOBS,
    SAID_CANT,
    SAID_FAILED,
    SAID_FULL,
    SAID_NO_JOBS,
    SAID_NONE_RUNNING,
    SAID_ON_IT,
    SAID_PAUSED,
    SAID_REJECTED,
    SAID_RUNNING,
)
from .shorts import slugify


class _JobMixin:
    """`_start` and `status_line` of `YoutubeLongSkill`."""

    def _jobs(self, ctx: SkillContext) -> JobManager | None:
        return getattr(ctx.assistant, "jobs", None)

    def _running(self, jobs: JobManager):
        job = jobs.get(self._job_id) if self._job_id else None
        return job if job is not None and job.status == RUNNING else None

    @staticmethod
    def _progress(tail: list[str]) -> tuple[str, str, str]:
        """(stage, a, b) from the last progress line of a job: "rendering 7/12" is ("rendering", "7", "12")."""
        for line in reversed(tail):
            if line.startswith("Error:"):
                continue
            stage, _, count = line.partition(" ")
            a, _, b = count.partition("/")
            return stage, a, b
        return "", "", ""

    def status_line(self, ctx: SkillContext) -> str:
        """From the job's memory only, so the answer is instant."""
        jobs = self._jobs(ctx)
        job = jobs.get(self._job_id) if jobs is not None and self._job_id else None
        if job is None:
            return SAID_NONE_RUNNING
        stage, a, b = self._progress(job.output_tail)
        if job.status == FAILED:
            note = next((ln[len("Error: "):] for ln in reversed(job.output_tail) if ln.startswith("Error:")),
                        "it hit a problem")
            if stage == REJECTED_STAGE:  # nothing to pick up: the next request writes a new script
                return SAID_REJECTED.format(note=note.rstrip("."))
            return SAID_FAILED.format(stage=_STAGE_NAMES.get(stage, "the start").format(a=a or "?"),
                                      note=note.rstrip("."))
        if job.status != RUNNING and job.status != FINISHED:
            return SAID_NONE_RUNNING
        return self._said(stage, a, b)

    @staticmethod
    def _said(stage: str, a: str, b: str) -> str:
        for key, line in _PROGRESS:
            if key == stage:
                return line.format(a=a, b=b)
        return "Getting started, sir."

    @staticmethod
    def _missing() -> str | None:
        """Why this PC can't make long videos, or None. Run when the first request arrives."""
        if ffmpeg_path() is None:
            return "ffmpeg isn't installed"
        return scenes.missing_reason()

    async def _start(self, ctx: SkillContext, topic: str) -> str:
        jobs = self._jobs(ctx)
        if jobs is None:
            return SAID_NO_JOBS
        if (job := self._running(jobs)) is not None:
            stage, a, b = self._progress(job.output_tail)
            return SAID_RUNNING.format(progress=self._said(stage, a, b))
        if self._starting:  # the voice and the phone asked within the same moment: one job, not two
            return SAID_RUNNING.format(progress=self._said("", "", ""))
        self._starting = True
        try:
            reason = await asyncio.to_thread(self._check)
            if reason:
                self.enabled = False
                return SAID_CANT.format(reason=reason)
            count = await asyncio.to_thread(draft_count, self.root)
            if count >= DRAFT_CAP and await asyncio.to_thread(resumable, self.root, slugify(topic)) is None:
                return SAID_FULL.format(n=count)
            parts = self._parts or self._live_parts(ctx)
            ids: list[str] = []

            async def go() -> None:
                await self._pipeline(topic, parts, jobs, ids[0], ctx)

            try:
                job_id = jobs.start_task(LABEL, go)
            except ToolsPaused:
                return SAID_PAUSED
            except TooManyJobs:
                return SAID_BUSY_JOBS
            ids.append(job_id)
            self._job_id = job_id
        finally:
            self._starting = False
        return SAID_ON_IT.format(topic=topic)

    def _live_parts(self, ctx: SkillContext) -> Parts:
        brain = ctx.assistant.brain

        async def draft(prompt: str) -> str:
            response = await brain.client.beta.messages.create(
                model=brain.model, system=SYSTEM, max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": REDACTOR.scrub(prompt)}])
            usage_ledger.record_api_usage_soon(brain.model, getattr(response, "usage", None), WORK)
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

        async def notify(text: str) -> object:
            notifier = getattr(ctx, "notifier", None)
            return await notifier.notify(text, budget=PUSH_BUDGET) if notifier is not None else None

        async def low(args: list[str], timeout: float) -> None:
            await run_ffmpeg(args, timeout, low_priority=True)

        return Parts(draft, edge_voice(self.voice), scenes.EdgeRenderer(low), low, notify)
