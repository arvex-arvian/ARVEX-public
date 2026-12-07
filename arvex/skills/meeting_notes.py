"""Saved meeting notes (#358): the meeting is saved when it stops, and you can ask for it later.

"Read me my standup notes", "what did I say I'd do yesterday?" and "open today's notes". Saving is silent
and happens in ``Assistant._meeting_done`` through ``save_meeting`` below. Files are in ``data/meetings/``
next to the database and never leave this PC. Reading back says the summary only, never the transcript.

Deleting (#360): "delete today's standup notes", "delete the last meeting notes", "delete all meeting notes".
ARVEX names what will go and only the full "yes, do it" deletes it (STRONG, through the assistant's own
confirmer), and so does "delete old meeting notes" (older than ``ARVEX_NOTES_KEEP_DAYS``, or 30 days). Notes
are kept until deleted: only when ``ARVEX_NOTES_KEEP_DAYS`` is set are older ones removed at start-up, on the
worker thread. Kept debug audio older than a day is always removed then. The action log gets a count, never a topic.

Split into small modules (#1748): the phrases, limits and `Ask` in `_meeting_notes_text`, parsing, the day words
and the commitments line in `_meeting_notes_parse`, the delete handle for the confirmer in `_meeting_notes_tool`,
setup, the prune, the action log and the save callbacks in `_meeting_notes_setup`, reading back and opening in
`_meeting_notes_ask`, deleting in `_meeting_notes_delete`. `SAVE_TIMEOUT` and `save_meeting` stay here, because
tests patch `SAVE_TIMEOUT` on this module.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re  # noqa: F401
import sqlite3  # noqa: F401
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass  # noqa: F401
from datetime import date, datetime, timedelta  # noqa: F401

from ..commands import _plain_sentence  # noqa: F401
from ..notes.messages import (  # noqa: F401
    COMMITMENTS,
    COMMITMENTS_MORE,
    CONFIRM_DELETE_ALL,
    CONFIRM_DELETE_OLD,
    CONFIRM_DELETE_ONE,
    DELETE_FAILED,
    DELETED_ALL,
    DELETED_OLD,
    DELETED_ONE,
    KEPT,
    MORE_THAT_DAY,
    NO_NOTES_DAY,
    NO_NOTES_NAME,
    NO_NOTES_YET,
    NO_OLD_NOTES,
    NOTHING_TAKEN_ON,
    OPEN_FAILED,
    OPENING,
    READ_HEADER,
    ROUGH_NO_COMMITMENTS,
)
from ..notes.session import LINE_OFF, NotesSession  # noqa: F401
from ..notes.store import MeetingNotes, SavedMeeting, known  # noqa: F401
from ..notes.summarize import SPOKEN_ITEM_WORDS, MeetingSummary, spoken  # noqa: F401
from ..notes.transcribe import TranscriptLine
from ..store import Store, StoreError  # noqa: F401
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext  # noqa: F401
from ._meeting_notes_ask import _AskMixin
from ._meeting_notes_delete import _DeleteMixin
from ._meeting_notes_parse import (  # noqa: F401
    _join,
    _ref,
    _said_on,
    _short,
    commitments_line,
    day_date,
    day_label,
    parse,
    when_said,
)
from ._meeting_notes_setup import _SetupMixin
from ._meeting_notes_text import (  # noqa: F401
    _COMMITMENTS,
    _DAY,
    _DAYS,
    _DELETE,
    _DELETE_ALL,
    _DELETE_OLD,
    _LATEST,
    _NAME,
    _NOT_A_NAME,
    _OPEN,
    _READ,
    _WEEKDAYS,
    OLD_DAYS,
    SPOKEN_COMMITMENTS,
    Ask,
)
from ._meeting_notes_tool import _DELETE_TOOL, _DELETES, _DeleteNotes  # noqa: F401

log = logging.getLogger(__name__)

SAVE_TIMEOUT = 15.0  # seconds for the disk and the index


class MeetingNotesSkill(_SetupMixin, _AskMixin, _DeleteMixin, Skill):
    name = "meeting_notes"
    order = 40  # before the web (90) and apps (100) skills, which would take "open today's notes" for an app
    guest_ok = False
    run_timeout = 45.0  # the question, the 10 s answer window and a line; 30 s is too close

    def __init__(self) -> None:
        self.notes: MeetingNotes | None = None
        self.now: Callable[[], datetime] = datetime.now
        self.startfile: Callable[[str], None] | None = getattr(os, "startfile", None)  # Windows only
        self._slugs: set[str] = set()  # names saved so far, so match() needs no disk
        self._keep_days = 0  # ARVEX_NOTES_KEEP_DAYS: 0 keeps notes until deleted (#360)
        self._off = False  # notes are switched off in the settings: loaded only to say so
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="meeting-notes")

    # --- saving (here, not in _meeting_notes_setup: tests patch SAVE_TIMEOUT on this module) ---

    async def save_meeting(self, session: NotesSession, lines: list[TranscriptLine], summary: MeetingSummary,
                           local_only: bool) -> bool:
        """Save a finished meeting. False if nobody said a word. Raises OSError or sqlite3.Error on a failure."""
        notes = self.notes
        if notes is None:
            raise OSError("meeting notes are not open")
        end = self.now()
        start = end - timedelta(seconds=max(0.0, session.clock() - session.started_at))
        job = asyncio.get_running_loop().run_in_executor(
            self._worker, notes.save, session.topic, start, end, local_only, summary, lines)
        try:
            saved = await asyncio.wait_for(asyncio.shield(job), SAVE_TIMEOUT)
        except asyncio.TimeoutError:  # the thread can't be stopped and may still save: say nothing, log how it ends
            log.warning("Saving the meeting notes is slow; finishing in the background")
            job.add_done_callback(self._saved_late)
            return True
        self._saved(saved)
        return saved is not None
