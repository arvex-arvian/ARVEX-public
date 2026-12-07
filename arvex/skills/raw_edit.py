"""Edit Dilshan's raw clips into a captioned Short (#2083): "edit these", "edit my clips", "edit my footage".

The work is `arvex/youtube/rawedit.py`; this skill is its voice side. ARVEX answers at once (no clips, no Whisper,
already busy, or "on it"), edits in the background with the local Whisper and ffmpeg below normal priority, then
says when it's ready or why not. The Short is an ordinary draft: it waits on the preview page and in the final-OK
queue as "upload", and nothing is uploaded or posted without Dilshan's yes. No Claude call; nothing leaves the PC.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ..youtube import preview
from ..youtube.edit import EditError
from ..youtube.ffmpeg import FfmpegError, Runner
from ..youtube.rawedit import LOW_PRIORITY, SAID_NO_CLIPS, RawEditResult, make_raw_edit
from ..youtube.rawedit_files import RawEditError, find_clips, inbox_root
from ..youtube.upload import OK_REF
from ..youtube.voiceover_audio import WordTimer
from . import Skill, SkillContext, env_str
from .raw_edit_words import (
    _EDIT,
    PUSH_TIMEOUT,
    SAID_ALREADY,
    SAID_BROKE,
    SAID_BUSY,
    SAID_FILE,
    SAID_NO_WHISPER,
    SAID_ON_IT,
    SAID_RENDER,
    _plain,
    done_line,
)
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)


class RawEditSkill(Skill):
    name = "raw_edit"

    def __init__(self, root: Path | None = None, runner: Runner = LOW_PRIORITY,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.root = root or ROOT  # the Shorts folder; the inbox is ../raw-inbox
        self._runner = runner
        self.clock = clock
        self.phone_host = ""
        self._job: asyncio.Task | None = None
        self._starting = False

    def setup(self, ctx: SkillContext) -> bool:
        self.phone_host = env_str("ARVEX_PHONE_HOST", "")
        return True

    def match(self, text: str) -> str | None:
        return "edit" if _EDIT.fullmatch(_plain(text)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if self._starting or (self._job is not None and not self._job.done()):
            return SAID_BUSY
        timer = getattr(getattr(ctx, "assistant", None), "transcriber", None)
        if not hasattr(timer, "word_times"):
            return SAID_NO_WHISPER
        self._starting = True  # a second request during the inbox look below is busy too, never a second job
        try:
            clips = await asyncio.to_thread(find_clips, inbox_root(self.root), time.time())
        finally:
            self._starting = False
        if not clips:
            return SAID_NO_CLIPS
        self._job = asyncio.get_running_loop().create_task(self._edit_job(ctx, timer), name="arvex-raw-edit")
        self._job.add_done_callback(self._job_done)
        return SAID_ON_IT

    async def edit_line(self, ctx: SkillContext, timer: WordTimer) -> tuple[str, RawEditResult | None]:
        """The edit as one spoken line, and its result when a new Short was made."""
        from ..autopilot.jobs import ask_ok  # the final-OK queue lives there; imported late to keep packages apart

        try:
            result = await make_raw_edit(inbox_root(self.root), self.root, timer, self._runner, self.clock)
        except RawEditError as exc:
            return str(exc), None
        except (FfmpegError, EditError) as exc:
            log.warning("The raw edit didn't render (%s)", type(exc).__name__)
            return SAID_RENDER, None
        except OSError as exc:
            log.warning("The raw edit hit a file problem (%s)", type(exc).__name__)
            return SAID_FILE, None
        except Exception as exc:
            log.warning("The raw edit failed (%s)", type(exc).__name__)
            return SAID_BROKE, None
        if result.skipped:
            return SAID_ALREADY, None
        name = result.folder.path.name
        try:
            await asyncio.to_thread(preview.set_waiting, self.root, True)
            await ask_ok("upload", "the edit of your raw clips", ref=OK_REF + name)
        except Exception as exc:  # the Short is made; a queue problem must not hide that
            log.warning("The raw edit wasn't queued for your OK (%s)", type(exc).__name__)
        return done_line(result.seconds, result.notes), result

    async def _edit_job(self, ctx: SkillContext, timer: WordTimer) -> None:
        line, result = await self.edit_line(ctx, timer)
        say = getattr(getattr(ctx, "assistant", None), "say", None)
        try:
            if say is not None and await say(line):
                return
        except Exception as exc:
            log.warning("The raw edit line wasn't spoken (%s)", type(exc).__name__)
        notifier = getattr(ctx, "notifier", None)
        if notifier is None:
            return
        link = preview.push_link(self.phone_host, result.folder.path.name) if result else ""
        try:
            await asyncio.wait_for(notifier.notify(f"{line} {link}".strip()), PUSH_TIMEOUT)
        except Exception as exc:
            log.warning("The raw edit note wasn't sent (%s)", type(exc).__name__)

    @staticmethod
    def _job_done(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.warning("The raw edit job failed (%s)", type(task.exception()).__name__)

    async def close(self) -> None:
        if self._job is not None and not self._job.done():
            self._job.cancel()
            try:
                await self._job
            except (asyncio.CancelledError, Exception):
                pass
