"""Saved meeting notes: reading back, the commitments and opening the file, as a mixin of `MeetingNotesSkill`.
Split from meeting_notes.py (#1748)."""

from __future__ import annotations

import asyncio
import logging
from datetime import date

from ..notes.messages import (
    MORE_THAT_DAY,
    NO_NOTES_DAY,
    NO_NOTES_NAME,
    NO_NOTES_YET,
    OPEN_FAILED,
    OPENING,
    READ_HEADER,
)
from ..notes.session import LINE_OFF
from ..notes.store import MeetingNotes, SavedMeeting
from ..notes.summarize import spoken
from . import SkillContext
from ._meeting_notes_parse import commitments_line, day_date, day_label, parse, when_said
from ._meeting_notes_text import Ask
from ._meeting_notes_tool import _DELETES

log = logging.getLogger("arvex.skills.meeting_notes")  # the name it logged under before the split (#1748)


class _AskMixin:
    """`match`, `run`, `_find` and `_open` of `MeetingNotesSkill`."""

    # --- asking ---

    def match(self, text: str) -> Ask | None:
        return parse(text, self._slugs)

    async def run(self, ctx: SkillContext, request: Ask) -> str:
        assistant = ctx.assistant
        if self._off or (assistant is not None and not getattr(assistant, "notes_enabled", True)):
            return LINE_OFF
        notes = self.notes
        if notes is None:
            return NO_NOTES_YET
        if request.kind in _DELETES:
            return await self._delete(ctx, notes, request)
        found = await self._call(self._find, notes, request, self.now().date())
        if isinstance(found, str):
            return found
        meetings, day = found
        if request.kind == "commitments":
            return commitments_line(meetings, day)
        meeting = meetings[-1]  # the newest of the day
        name = meeting.topic or "meeting"
        if request.kind == "open":
            return await self._open(notes, meeting, name)
        more = f" {MORE_THAT_DAY}" if len(meetings) > 1 and request.day else ""
        return f"{READ_HEADER.format(name=name, day=day_label(day))} {spoken(meeting.summary, '')}{more}"

    def _find(self, notes: MeetingNotes, ask: Ask, today: date) -> str | tuple[list[SavedMeeting], str]:
        """The meetings asked for (oldest first) and how their day is said, or the line for "none"."""
        if ask.day:
            found = notes.on_day(day_date(ask.day, today), before_noon=ask.day == "this morning")
            if found:
                return found, ask.day
            return NO_NOTES_YET if notes.latest() is None else NO_NOTES_DAY.format(day=day_label(ask.day))
        meeting = notes.named(ask.name) if ask.name else notes.latest()
        if meeting is None:
            return NO_NOTES_YET if notes.latest() is None else NO_NOTES_NAME.format(name=ask.name)
        return [meeting], when_said(meeting.start, today)

    async def _open(self, notes: MeetingNotes, meeting: SavedMeeting, name: str) -> str:
        try:
            path = notes.path_of(meeting)
            if self.startfile is None or path.suffix != ".md" or not path.is_file():  # never run what a row names
                raise OSError("cannot open")
            await asyncio.get_running_loop().run_in_executor(None, self.startfile, str(path))
        except (OSError, ValueError) as exc:
            log.warning("Couldn't open the meeting notes: %s", type(exc).__name__)
            return OPEN_FAILED
        return OPENING.format(name=name)
