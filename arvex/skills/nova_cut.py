"""The Sunday Short cut from the week's long Nova video (#1115): "cut a Short from this week's Nova video",
"turn the Sunday Short off" / "on", "is the Sunday Short ready?".

The work is `arvex/youtube/cut.py`; this skill is its voice side and the one place the autopilot's `nova_long_cut`
job calls (`cut_and_queue`). A cut is an ordinary Short folder, so the preview page, the one phone push, "review the
Short" and "upload the Short" all work on it unchanged, and nothing is uploaded or posted without Dilshan's yes: the
Short waits in the final-OK queue as "upload the new Short". The on/off switch is `sunday_cut` in
`shorts-settings.json`, so it survives a restart. One Claude call (plus a fix pass) a week; no audio leaves the PC.

The commands and spoken lines live in `nova_cut_words.py` and the cut itself in `nova_cut_work.py` (#1752); they are
imported back here, so `from arvex.skills.nova_cut import X` still works.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ..usage import WORK  # noqa: F401
from ..usage import ledger as usage_ledger  # noqa: F401
from ..vault.redact import REDACTOR  # noqa: F401
from ..youtube import preview, slots  # noqa: F401
from ..youtube.cut import (  # noqa: F401
    APPROVED,
    BLOCKED,
    BROKEN,
    MAKING,
    NO_LONG,
    NOT_CUT,
    PICKED,
    READY,
    UPLOADED_STATE,
    Brain,
    CutError,
    CutResult,
    cut_state,
    long_root,
    make_cut,
    this_weeks_long,
)
from ..youtube.edit import SAID_FAILED  # noqa: F401
from ..youtube.ffmpeg import FfmpegError, Runner, run_ffmpeg  # noqa: F401
from ..youtube.upload import OK_REF  # noqa: F401
from . import Skill, SkillContext, env_str, strip_fillers  # noqa: F401
from .nova_cut_words import (  # noqa: F401
    _CUT,
    _EXTRA,
    _OFF,
    _ON,
    _READY,
    MAX_TOKENS,
    OFF_NOTE,
    PUSH_BUDGET,
    PUSH_TIMEOUT,
    SAID_ALREADY,
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_BUSY,
    SAID_FILE,
    SAID_NO_LONG,
    SAID_ON_IT,
    SAID_READY,
    SAID_SAVE_FAILED,
    SAID_SWITCHED_OFF,
    SAID_SWITCHED_ON,
    STATE_LINES,
    _plain,
)
from .nova_cut_work import NovaCutWork
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)


class NovaCutSkill(NovaCutWork, Skill):
    name = "nova_cut"

    def __init__(self, root: Path | None = None, brain: Brain | None = None, runner: Runner = run_ffmpeg,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.root = root or ROOT  # the Shorts folder; the long videos sit in ../nova/long
        self._brain = brain
        self._runner = runner
        self.clock = clock
        self.phone_host = ""
        self._job: asyncio.Task | None = None
        self._cutting = asyncio.Lock()  # the voice request and the Sunday job must not both cut one video

    def setup(self, ctx: SkillContext) -> bool:
        self.phone_host = env_str("ARVEX_PHONE_HOST", "")
        return True

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _CUT.fullmatch(t):
            return "cut"
        if _OFF.fullmatch(t):
            return "off"
        if _ON.fullmatch(t):
            return "on"
        if _READY.fullmatch(t):
            return "status"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request in ("off", "on"):
            return await self._switch(request == "on")
        if request == "status":
            return await self._status()
        if self._job is not None and not self._job.done():
            return SAID_BUSY
        self._job = asyncio.get_running_loop().create_task(self._cut_job(ctx), name="arvex-nova-cut")
        self._job.add_done_callback(self._job_done)
        return SAID_ON_IT

    # --- the switch and the status ---

    async def _switch(self, on: bool) -> str:
        settings = await asyncio.to_thread(slots.load, self.root)
        if settings.sunday_cut == on:
            return SAID_ALREADY_ON if on else SAID_ALREADY_OFF
        old, settings.sunday_cut = settings.sunday_cut, on
        try:
            await asyncio.to_thread(slots.save, self.root, settings)
        except OSError as exc:
            log.warning("The Sunday Short setting wasn't saved (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED.format(state="on" if old else "off")
        return SAID_SWITCHED_ON if on else SAID_SWITCHED_OFF

    async def enabled(self) -> bool:
        return (await asyncio.to_thread(slots.load, self.root)).sunday_cut

    async def _status(self) -> str:
        state, detail = await asyncio.to_thread(cut_state, self.root, self.clock().date())
        if state == BLOCKED:
            line = f"It's made, sir, but it can't be approved yet: {detail}."
        elif state == BROKEN:
            line = f"{detail} Sir."
        else:
            line = STATE_LINES[state]
        return line if await self.enabled() else line + OFF_NOTE

    # --- the cut: `cut_and_queue`, `cut_line` and their helpers are in NovaCutWork (nova_cut_work.py) ---

    @staticmethod
    def _job_done(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.warning("The Sunday Short job failed (%s)", type(task.exception()).__name__)

    async def close(self) -> None:
        if self._job is not None and not self._job.done():
            self._job.cancel()
            try:
                await self._job
            except (asyncio.CancelledError, Exception):
                pass
