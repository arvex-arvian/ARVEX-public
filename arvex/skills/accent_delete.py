""""Delete my accent recordings" (#682): asks once, then removes the clips and their reports.

Moved out of `accent.py` (#1752); `from arvex.skills.accent import DeleteSession` still works.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from . import Session, SessionIO
from .accent_words import _YES, ANSWER_SECONDS, SAID_DELETED, SAID_KEPT, SAID_NO_RECORDINGS, _clips, _plain

log = logging.getLogger(__name__)


class DeleteSession(Session):
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    async def run(self, io: SessionIO) -> str:
        count = len(await asyncio.to_thread(_clips, self.folder))
        if not count:
            return SAID_NO_RECORDINGS
        if not await io.say(f"Delete all {count} accent recordings and their reports?"):
            return ""
        answer = await io.listen(ANSWER_SECONDS)
        if answer.stopped or _plain(answer.text) not in _YES:
            return SAID_KEPT
        try:
            await asyncio.to_thread(self._delete)
        except OSError:
            log.warning("Couldn't delete the accent recordings", exc_info=True)
            return "I couldn't delete them all. Please try again."
        return SAID_DELETED

    def _delete(self) -> None:
        for wav in _clips(self.folder):
            wav.with_suffix(".txt").unlink(missing_ok=True)
            wav.unlink(missing_ok=True)
        for name in self.folder.glob("report.*"):
            name.unlink(missing_ok=True)
        (self.folder / "session.json").unlink(missing_ok=True)  # lines.txt stays: they are yours to edit
