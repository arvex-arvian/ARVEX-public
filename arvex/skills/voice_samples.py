"""The longer reading set for training ARVEX on Dilshan's own voice (#1065, step 1 of 4).

"ARVEX, record my reading set" is a guided session: ARVEX shows one line at a time from a set of 100 (commands, names,
Sri Lankan and Australian places, tech words: `docs/voice-reading-set.txt`), records Dilshan reading it, and moves on.
Ten lines a session, the lines with no recording first, so he can do a few sessions over the week. "How many lines
have I recorded" says how far he is; "delete my voice samples" removes them all after a yes.

Each recording is saved on this PC only, in `data/voice-samples/` (git-ignored, never uploaded): `NNN.wav` (16 kHz
mono), `NNN.txt` (the line read) and one row in `samples.jsonl` with what Whisper heard then, so the fine-tuning step
(#1065 step 2) has its training pairs and a "before" word error rate. Nothing here calls Claude or the network.
Recording takes the owner's voice (`Tier.CONFIRM`): a guest can't add their voice to his training set.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..commands import is_stop_command
from ..tools.base import Tier
from ..voice_samples_store import (  # noqa: F401 - re-exported: tests and the skill use these names
    FOLDER,
    LINES_PER_SESSION,
    LINES_SOURCE,
    MANIFEST,
    ROOT,
    delete_samples,
    pick,
    read_set,
    recorded,
    save_sample,
)
from . import Heard, Session, SessionIO, Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

LISTEN_SECONDS = 12.0
TITLE = "Reading set"

SAID_INTRO = ("Ten lines from your reading set. Read each one when it appears. Say skip or stop at any time. "
              "Read this one.")
SAID_NEXT = "Read this one."
SAID_AGAIN = "I didn't catch that. Have another go."
SAID_ALL_DONE = "You've recorded all of your reading set. Say delete my voice samples to start again."
SAID_NO_LINES = "I haven't got a reading set."
SAID_SAVE_FAILED = "I couldn't save the recording, so I'll stop there."
SAID_NONE = "You haven't recorded any of your reading set yet. Say record my reading set to start."
SAID_DELETE_ASK = "Delete all {n} of your voice samples? Say yes to delete them."
SAID_DELETED = "Deleted your voice samples."
SAID_KEPT = "Kept them."

_RECORD = re.compile(r"(?:record|start|continue|do) (?:my |the )?"
                     r"(?:reading set|voice samples|voice training(?: lines)?)"
                     r"|read (?:my |the )?(?:reading set|training lines)")
_PROGRESS = re.compile(r"how many (?:lines|voice samples) (?:have i|did i) (?:recorded|record)(?: so far)?"
                       r"|how far (?:am i|have i got) (?:with|through) (?:my |the )?reading set")
_DELETE = re.compile(r"delete (?:all )?my voice samples")
_SKIP = {"skip", "skip it", "skip this", "skip this one", "next", "next one"}
_YES = {"yes", "yes please", "yeah", "go ahead", "delete them"}
_EXTRA = ("now", "for me", "please")


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


def progress_line(folder: Path, total: int) -> str:
    done = len(recorded(folder))
    if not done:
        return SAID_NONE
    if done >= total:
        return SAID_ALL_DONE
    return f"You've recorded {done} of {total} lines. {total - done} to go."


class ReadingSession(Session):
    tier = Tier.CONFIRM  # only the owner's voice may add to his training set

    def __init__(self, folder: Path, source: Path = LINES_SOURCE) -> None:
        self.folder, self.source = folder, source

    async def run(self, io: SessionIO) -> str:
        try:
            lines = await asyncio.to_thread(read_set, self.folder, self.source)
        except OSError:
            log.warning("Couldn't read the reading set", exc_info=True)
            return SAID_NO_LINES
        if not lines:
            return SAID_NO_LINES
        todo = await asyncio.to_thread(pick, self.folder, lines)
        if not todo:
            return SAID_ALL_DONE
        saved = 0
        for step, (number, text) in enumerate(todo, start=1):
            await io.show({"title": TITLE, "text": text, "step": step, "total": len(todo),
                           "result": f"line {number} of {len(lines)}"})
            if not await io.say(SAID_INTRO if step == 1 else SAID_NEXT):
                break
            heard = await self._read(io)
            if heard is None:
                break
            if _plain(heard.text) in _SKIP:
                continue
            try:
                await asyncio.to_thread(save_sample, self.folder, number, text, heard)
            except OSError:
                log.warning("Couldn't save a voice sample", exc_info=True)
                await io.show(None)
                return SAID_SAVE_FAILED
            saved += 1
        await io.show(None)
        done = len(await asyncio.to_thread(recorded, self.folder))
        return f"Saved {saved} {'line' if saved == 1 else 'lines'}. You've recorded {done} of {len(lines)}."

    async def _read(self, io: SessionIO) -> Heard | None:
        """A skip, or words with their audio. None ends the session (a stop, or nothing heard twice)."""
        for attempt in (1, 2):
            heard = await io.listen(LISTEN_SECONDS)
            if heard.stopped or is_stop_command(heard.text):
                return None
            if heard.text and (heard.audio is not None or _plain(heard.text) in _SKIP):
                return heard
            if attempt == 1 and not await io.say(SAID_AGAIN):
                return None
        return None


class DeleteSamplesSession(Session):
    tier = Tier.CONFIRM

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    async def run(self, io: SessionIO) -> str:
        count = len(await asyncio.to_thread(recorded, self.folder))
        if not count:
            return SAID_NONE
        if not await io.say(SAID_DELETE_ASK.format(n=count)):
            return SAID_KEPT
        answer = await io.listen(8.0)
        if answer.stopped or _plain(answer.text) not in _YES:
            return SAID_KEPT
        await asyncio.to_thread(delete_samples, self.folder)
        return SAID_DELETED


class VoiceSamplesSkill(Skill):
    name = "voice_samples"

    def __init__(self, source: Path = LINES_SOURCE) -> None:
        self.folder: Path | None = None
        self.source = source

    def setup(self, ctx: SkillContext) -> bool:
        db_path = getattr(ctx.settings, "db_path", None)
        self.folder = Path(db_path).parent / FOLDER if db_path else None
        return True

    def match(self, text: str) -> str | None:
        return "progress" if _PROGRESS.fullmatch(_plain(text)) else None

    def session(self, ctx: SkillContext, request: str) -> Session | None:
        if self.folder is None:
            return None
        plain = _plain(request)
        if _RECORD.fullmatch(plain):
            return ReadingSession(self.folder, self.source)
        if _DELETE.fullmatch(plain):
            return DeleteSamplesSession(self.folder)
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if self.folder is None:
            return SAID_NONE
        try:
            total = len(await asyncio.to_thread(read_set, self.folder, self.source))
        except OSError:
            return SAID_NO_LINES
        return await asyncio.to_thread(progress_line, self.folder, total)
