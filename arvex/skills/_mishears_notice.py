"""The one-time notice that corrections are being noted (#1065 review): learning is on by default, so the first
time a correction is noted ARVEX says so once and asks whether to stop. Only a clear "yes" switches the log off (the
saved choice, as "stop learning from me"): `answer(False)` also means silence, an unclear answer or a new request, so
it keeps learning on. The notice is asked once ever: that it was given is saved in the data folder, whatever the answer.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from . import Question
from ._mishears_words import SAID_OFF_KEPT

log = logging.getLogger("arvex.skills.mishears")

NOTICE_FILE = "mishears_notice.json"  # {"given": true} once ARVEX has said it notes corrections
NOTICE = ("By the way, I'm noting that correction on this PC to learn your accent. Shall I stop learning from your "
          "corrections?")
SAID_KEEP_LEARNING = "Right, I'll keep learning. Say \"stop learning from me\" any time."


class MishearNotice:
    data: Path | None
    on: bool
    _notice_due: bool = False
    _notice_given: bool = True  # until `_load_notice` reads the folder: never nag before setup
    _notice_saving: asyncio.Future[None] | None = None

    def _load_notice(self) -> None:
        self._notice_given = self.data is not None and (self.data / NOTICE_FILE).is_file()

    def _first_noted(self) -> None:
        """A correction was just noted: the notice is due if it was never given."""
        if not self._notice_given:
            self._notice_due = True

    def _notice_question(self, busy: bool) -> Question | None:
        if not self._notice_due or busy or not self.on:
            return None
        self._notice_due, self._notice_given = False, True
        self._notice_saving = asyncio.ensure_future(self._save_notice())  # given once asked, answered or not

        async def answer(yes: bool) -> str:
            if not yes:  # a no, silence or a new request: learning stays on (the default, #1065)
                return SAID_KEEP_LEARNING
            await self._set_on(False)
            return SAID_OFF_KEPT  # the correction just noted stays until "forget my corrections"

        return Question(NOTICE, answer)

    async def _save_notice(self) -> None:
        try:
            await asyncio.to_thread(self._write_json, self.data / NOTICE_FILE, {"given": True})
        except OSError as exc:
            log.warning("Couldn't save that the learning notice was given (%s)", type(exc).__name__)
