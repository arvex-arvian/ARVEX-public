"""A local note of what ARVEX misheard, on by default, and an offer to fix a repeat mishear for good (#683).

On by default since #1065 (Dilshan wants ARVEX to learn his accent). `ARVEX_MISHEAR_LOG=off` or "stop learning
from me" turns it off, and the choice is saved; the first noted correction says so once (`_mishears_notice.py`).
When on, each correction (see `Assistant._corrected`) adds one text-only line to `mishears.jsonl` in the data
folder next to `arvex.db`, capped at the newest 500. When the same one-word mishear (`acex` -> `ARVEX`) has
been corrected twice, `take_question` hands the assistant a yes/no offer to add it to `fixups.txt`; a clear
yes does so and the running transcriber hears it at once. Nothing is uploaded, Claude is never called, and the
heard and meant words are never written to the app log.

Split (#1751): the spoken text and command reading live in `_mishears_words.py`, the file work in
`_mishears_files.py`. Both are re-exported here, so `mishears.<name>` keeps working.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..heard import LEFT_ALONE
from ..memory import SAID_WIPE_CANCELLED
from ..stt import load_fixups
from . import Question, Skill, SkillContext, env_str
from ._mishears_files import (  # noqa: F401  (the moved file work, re-exported)
    DECLINED_FILE,
    KEEP,
    LOG_FILE,
    SETTING_FILE,
    SLACK,
    MishearFiles,
    _key,
)
from ._mishears_notice import MishearNotice
from ._mishears_words import (  # noqa: F401  (the moved text and command reading, re-exported)
    CONFIRM_FORGET,
    OFFER,
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_DELETE_FAILED,
    SAID_FORGOT,
    SAID_NOTHING_NOTED,
    SAID_OFF,
    SAID_OFF_KEPT,
    SAID_ON,
    SAID_SAVE_FAILED,
    SAID_STATUS_OFF,
    SAID_STATUS_OFF_KEPT,
    SAID_STATUS_ON,
    SAID_STATUS_ON_NONE,
    _count,
    mishear_command,
)
from .vocabulary import SAID_FIXUP, push_words

log = logging.getLogger(__name__)


class MishearSkill(MishearNotice, MishearFiles, Skill):
    name = "mishears"

    def __init__(self) -> None:
        self.on = False
        self.data: Path | None = None
        self.ctx: SkillContext | None = None
        self._lock = asyncio.Lock()  # one read-modify-write of the files at a time
        self._declined: set[str] = set()
        self._offered: set[str] = set()  # asked this session, whatever the answer
        self._offer: tuple[str, str] | None = None  # (heard, meant) waiting to be asked
        self._confirm: Question | None = None  # "forget my corrections" waiting for its yes

    def setup(self, ctx: SkillContext) -> bool:
        db_path = getattr(ctx.settings, "db_path", None)
        if db_path is None:
            log.info("Mishear log is off: no data folder")
            return False
        self.ctx = ctx
        self.data = Path(db_path).parent
        # On unless switched off (#1065): blank or anything but an off word keeps learning
        self.on = env_str("ARVEX_MISHEAR_LOG", "on").strip().lower() not in {"off", "0", "false", "no"}
        saved = self._read_json(self.data / SETTING_FILE)
        if isinstance(saved, dict) and isinstance(saved.get("on"), bool):
            self.on = saved["on"]
        declined = self._read_json(self.data / DECLINED_FILE)
        if isinstance(declined, list):
            self._declined = {k for k in declined if isinstance(k, str)}
        self._load_notice()
        return True

    def match(self, text: str) -> str | None:
        return mishear_command(text)

    # --- voice commands ----------------------------------------------------
    async def run(self, ctx: SkillContext, request: str) -> str:
        log.info("Mishear command: %s", request)
        if request == "on":
            if self.on:
                return SAID_ALREADY_ON
            await self._set_on(True)
            return SAID_ON
        if request == "off":
            if not self.on:
                return SAID_ALREADY_OFF
            await self._set_on(False)
            return SAID_OFF_KEPT if await self._noted() else SAID_OFF
        n = await self._noted()
        if request == "status":
            if self.on:
                return SAID_STATUS_ON.format(n=_count(n)) if n else SAID_STATUS_ON_NONE
            return SAID_STATUS_OFF + (SAID_STATUS_OFF_KEPT.format(n=_count(n)) if n else "")
        if not n:
            return SAID_NOTHING_NOTED
        self._confirm = Question("", self._forget)
        return CONFIRM_FORGET.format(n=_count(n))

    async def _set_on(self, on: bool) -> None:
        self.on = on
        if not on:
            self._offer = None
        try:
            async with self._lock:
                await asyncio.to_thread(self._write_json, self.data / SETTING_FILE, {"on": on})
        except OSError as exc:
            log.warning("Couldn't save the mishear setting (%s); it lasts until ARVEX restarts.", exc)

    async def _noted(self) -> int:
        return len(await asyncio.to_thread(self._records))

    async def _forget(self, yes: bool) -> str:
        if not yes:
            return SAID_WIPE_CANCELLED
        try:
            async with self._lock:
                await asyncio.to_thread(self._delete)
        except OSError as exc:
            log.warning("Couldn't delete the mishear notes (%s)", exc)
            return SAID_DELETE_FAILED
        self._declined.clear()
        self._offer = None
        return SAID_FORGOT

    # --- the log -----------------------------------------------------------
    async def on_correction(self, heard: str, meant: str) -> None:
        """A correction happened (called by the assistant). Does nothing at all while the log is off."""
        if not self.on or self.data is None:
            return
        try:
            async with self._lock:
                count, pair = await asyncio.to_thread(self._record, heard, meant)
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("Couldn't save mishears (%s)", type(exc).__name__)
            return
        log.info("Mishear logged")
        self._first_noted()
        if pair is None or count < 2 or self._offer is not None:
            return
        key = _key(*pair)
        if key in self._declined or key in self._offered:
            return
        if pair[0].lower() in await asyncio.to_thread(load_fixups, self.data / "fixups.txt"):
            return
        self._offer = pair

    def take_question(self, busy: bool = False) -> Question | None:
        """The forget confirmation, or (unless ARVEX's own reply ended in a question) the one waiting offer."""
        if self._confirm is not None:
            question, self._confirm = self._confirm, None
            return question
        if (notice := self._notice_question(busy)) is not None:
            return notice
        if self._offer is None or busy or not self.on:
            return None
        pair, self._offer = self._offer, None
        self._offered.add(_key(*pair))

        async def answer(yes: bool) -> str:
            return await (self._fix(pair) if yes else self._decline(pair))

        return Question(OFFER.format(h=pair[0], m=pair[1]), answer)

    async def _fix(self, pair: tuple[str, str]) -> str:
        try:
            async with self._lock:
                words, fixups = await asyncio.to_thread(self._write_fixup, pair)
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("Couldn't save the fix-up (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED
        push_words(self.ctx, words, fixups)
        return SAID_FIXUP.format(a=pair[0], b=pair[1])

    async def _decline(self, pair: tuple[str, str]) -> str:
        self._declined.add(_key(*pair))
        try:
            async with self._lock:
                await asyncio.to_thread(self._write_json, self.data / DECLINED_FILE, sorted(self._declined))
        except OSError as exc:
            log.warning("Couldn't save the declined fix-ups (%s)", exc)
        return LEFT_ALONE
