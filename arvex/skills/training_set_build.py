""""Build your training set" by voice (#37): the same build as `python -m arvex.training_set`, on this PC only.

"build / refresh / update your training set" rebuilds `data/training/` from the daily log; "how many chats could
you use for training?" is a dry run that writes nothing. Both go through `training_set.refresh`, so the voice and
the CLI give the same files and counts, and neither ever replaces a good set with an empty one. No Claude call, no
network, owner only. ARVEX says two numbers, never a chat; log lines carry the outcome only.

The build runs on the memory store's one worker thread, on purpose: the daily log's "forget a day", wipe and
expiry also run there and delete these files, so a build can never put back a day that is being forgotten.
Words and lines: `_training_set_build_words.py`.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

from ..daylog_base import _META_ENABLED
from ..training_set import Outcome, refresh
from . import Skill, SkillContext
from . import _training_set_build_words as words

log = logging.getLogger(__name__)

INTERIM_AFTER = 1.5  # seconds: a slower build says "Building it now" first, so speech starts within 2 s


class TrainingSetBuildSkill(Skill):
    name = "training_set_build"
    order = 94  # before persona_training (95), in case either one's phrases are ever widened

    def __init__(self) -> None:
        self.memory = None
        self.db_path: Path | None = None
        self.user_name = ""

    def setup(self, ctx: SkillContext) -> bool:
        db_path = getattr(ctx.settings, "db_path", None)
        if ctx.memory is None or not db_path:
            log.info("Training set build is off: there is no local database")
            return False
        self.memory, self.db_path = ctx.memory, Path(db_path)
        self.user_name = getattr(ctx.settings, "user_name", "") or ""
        return True

    def match(self, text: str) -> str | None:
        return words.parse(text)

    async def run(self, ctx: SkillContext, request: str) -> AsyncIterator[str]:
        return self._speak(request == "count")

    def _job(self, dry_run: bool) -> Outcome | str:
        """On the memory worker: "off" if the daily log is switched off, else the build's outcome."""
        try:
            rows = self.memory.store.execute("SELECT value FROM meta WHERE key = ?", (_META_ENABLED,))
        except sqlite3.Error:
            return Outcome(0, 0, False, "unreadable")
        if not rows or rows[0][0] != "1":
            return "off"
        return refresh(self.db_path, self.user_name, dry_run)

    async def _speak(self, dry_run: bool) -> AsyncIterator[str]:
        job = asyncio.ensure_future(self.memory.run(lambda: self._job(dry_run)))
        try:
            done = await asyncio.wait_for(asyncio.shield(job), INTERIM_AFTER)
        except asyncio.TimeoutError:
            yield words.SAID_BUILDING
            done = await job
        yield self._line(done, dry_run)

    @staticmethod
    def _line(done: Outcome | str, dry_run: bool) -> str:
        if done == "off":
            log.info("Training set build: the daily log is off")
            return words.SAID_LOG_OFF
        log.info("Training set build: kept %d, left out %d, wrote %s, %s",
                 done.kept, done.left_out, done.wrote, done.reason or "ok")
        if done.reason == "unreadable":
            return words.SAID_UNREADABLE
        if done.reason == "empty":
            return words.SAID_NOTHING_DRY if dry_run else words.SAID_NOTHING
        return words.dry_line(done.kept, done.left_out) if dry_run else words.built_line(done.kept, done.left_out)
