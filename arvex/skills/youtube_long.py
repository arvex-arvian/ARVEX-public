"""Nova's weekly long video (#1114): "make Nova's long video about 10 free AI tools".

A background job (`arvex/jobs.py`) writes the script, speaks it with the Edge voice, draws one animated scene per
chapter on the PC, adds Nova in the corner and puts it together into a 5:00 to 8:00, 1920x1080 draft in
`data/youtube/nova/long/<date>-<slug>/`. It runs only while ARVEX is idle (it waits between steps when ARVEX is
busy), at below-normal priority, and the face stays idle. One push to the phone when the draft is ready. Nothing is
uploaded: "review the long video" is a guided CONFIRM session that asks Dilshan's four questions and approves only on
a spoken yes, and any change to the files afterwards makes the approval stale (`youtube/review.py`, `LONG`).

Other phrases: "how's the long video going?" (from the job's last progress line, memory only) and "read me the
chapters". All matched locally. Without ffmpeg, Playwright or an Edge/Chrome, the first request says so in one line
and the skill turns itself off. Off with ARVEX_YOUTUBE_LONG=0.

Split into small modules (#1747): the phrases and lines in `_youtube_long_text`, the draft folders in
`_youtube_long_files`, the review session in `_youtube_long_review`, setup and the phrases in `_youtube_long_voice`,
starting the job and the status answers in `_youtube_long_job`, the render in `_youtube_long_render`. `reject`,
`_write_json` and the job's `_build` stay here, because tests patch `_write_json` on this module.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

from ..youtube import styles
from ..youtube.longscript import write_long_script
from ..youtube.longvoice import (
    TIMELINE,
    LongVideoError,
    LongVideoRejected,
    Timeline,
    check_length,
    read_timeline,
    voice_chapters,
)
from ..youtube.plan import ShortFolder
from ..youtube.review import LONG, CheckResult, Review
from ..youtube.voiceover import DEFAULT_VOICE
from . import Skill, SkillContext
from ._youtube_long_files import (  # noqa: F401
    Parts,
    chapters_line,
    draft_count,
    last_hint,
    latest_long,
    long_root,
    newer,
    resumable,
)
from ._youtube_long_job import _JobMixin
from ._youtube_long_render import _RenderMixin
from ._youtube_long_review import LongReviewSession  # noqa: F401
from ._youtube_long_text import (  # noqa: F401
    CARD_NAME,
    DRAFT_CAP,
    FREE_STATES,
    HOST_IMAGE,
    IDLE_POLL,
    LABEL,
    LONG_ROOT,
    MAX_TOKENS,
    MAX_TOPIC_WORDS,
    NOTE_NOTHING_SAVED,
    PUSH_BUDGET,
    PUSH_TIMEOUT,
    REJECTED,
    REJECTED_SCRIPT,
    REJECTED_STAGE,
    SAID_ASK_APPROVE,
    SAID_AUTO_OK,
    SAID_BUSY_JOBS,
    SAID_CANT,
    SAID_FAILED,
    SAID_FIX_FIRST,
    SAID_FULL,
    SAID_KEPT,
    SAID_LONG_APPROVED,
    SAID_NO_JOBS,
    SAID_NO_LONG,
    SAID_NONE_RUNNING,
    SAID_ON_IT,
    SAID_PAUSED,
    SAID_READY,
    SAID_REJECTED,
    SAID_REVIEW_AGAIN_STALE,
    SAID_RUNNING,
    SAID_SAVE_FAILED,
    SCRIPT,
)
from ._youtube_long_voice import _VoiceMixin
from .shorts import new_folder, slugify

log = logging.getLogger(__name__)


def reject(folder: Path, exc: LongVideoRejected) -> None:
    """Mark a draft that failed a hard check: `script.json` becomes `script.rejected.json` (nothing is deleted) and
    `rejected.json` keeps why and the hint, so `resumable()` skips the folder and the rerun drafts afresh."""
    os.replace(folder / SCRIPT, folder / REJECTED_SCRIPT)
    _write_json(folder / REJECTED, {"reason": str(exc), "hint": exc.hint})


def _write_json(path: Path, data: object) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class YoutubeLongSkill(_VoiceMixin, _JobMixin, _RenderMixin, Skill):
    name = "youtube_long"

    def __init__(self, root: Path | None = None, parts: Parts | None = None, host_image: Path = HOST_IMAGE,
                 today: Callable[[], date] = date.today, sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
                 check_prerequisites: Callable[[], str | None] | None = None) -> None:
        self.root = root or LONG_ROOT
        self._own_root = root is not None  # a root given here (the tests) is kept through setup()
        self._parts = parts
        self.host_image = host_image
        self.today = today
        self._sleep = sleep
        self._check = check_prerequisites or self._missing
        self.enabled = True
        self.phone_host = ""
        self.voice = DEFAULT_VOICE
        self._job_id: str | None = None
        self._starting = False  # a "make" between its checks and its job id: a second one in that gap waits
        self._ctx: SkillContext | None = None
        self._hub: Any = None

    # --- the job (_pipeline, the wrapper the background job runs, is in _youtube_long_voice) ---

    async def _build(self, topic: str, parts: Parts, progress: Callable[[str], None], ctx: SkillContext) -> None:
        slug = slugify(topic)
        folder = await asyncio.to_thread(resumable, self.root, slug)
        if folder is None:
            progress("scripting")
            await self._idle(ctx)
            hint = await asyncio.to_thread(last_hint, self.root, slug)  # the last draft's measured length
            script, left = await write_long_script(topic, parts.draft, styles.banned_handles(styles.load()), hint)
            if script is None or left:
                raise LongVideoError(NOTE_NOTHING_SAVED.format(problems="; ".join(left)[:200]))
            folder = await asyncio.to_thread(new_folder, self.root, self.today(), slug)  # only once a script passed
            await asyncio.to_thread(_write_json, folder / SCRIPT, script.to_json())
        script_path = folder / SCRIPT
        script = json.loads(await asyncio.to_thread(script_path.read_text, "utf-8"))
        timeline_path = folder / TIMELINE
        timeline: Timeline | None = None
        if newer(timeline_path, script_path) and (folder / "voice.wav").is_file():
            try:
                timeline = await asyncio.to_thread(read_timeline, timeline_path)
            except ValueError:
                timeline = None  # a broken timeline: record the voice again rather than fail every rerun
        if timeline is None:
            progress("voicing")
            await self._idle(ctx)
            timeline = await voice_chapters(script, folder, parts.edge, runner=parts.runner, progress=progress)
        try:
            check_length(timeline)  # before the expensive render
            await self._render_and_assemble(folder, script, timeline, parts, progress, ctx)
        except LongVideoRejected as exc:
            await asyncio.to_thread(reject, folder, exc)
            progress(REJECTED_STAGE)
            raise
        progress("checking")
        results: list[CheckResult] = await asyncio.to_thread(Review(ShortFolder(folder), LONG).results)
        log.info("Long video ready; %d of %d checks pass before Dilshan's answers",
                 sum(1 for r in results if r.passed is True), len(results))
        progress("ready")
        await self._push(parts, folder, script)
