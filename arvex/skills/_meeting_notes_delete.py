"""Saved meeting notes: deleting by voice (#360), as a mixin of `MeetingNotesSkill`. Split from meeting_notes.py
(#1748)."""

from __future__ import annotations

import logging
import sqlite3

from ..notes.messages import (
    CONFIRM_DELETE_ALL,
    CONFIRM_DELETE_OLD,
    CONFIRM_DELETE_ONE,
    DELETE_FAILED,
    DELETED_ALL,
    DELETED_OLD,
    DELETED_ONE,
    KEPT,
    NO_NOTES_NAME,
    NO_NOTES_YET,
    NO_OLD_NOTES,
)
from ..notes.store import MeetingNotes, known
from ..store import StoreError
from ..tools import Tier
from . import SkillContext
from ._meeting_notes_parse import day_label
from ._meeting_notes_text import OLD_DAYS, Ask
from ._meeting_notes_tool import _DELETE_TOOL

log = logging.getLogger("arvex.skills.meeting_notes")  # the name it logged under before the split (#1748)


class _DeleteMixin:
    """`_delete` of `MeetingNotesSkill`."""

    # --- deleting (#360) ---

    async def _delete(self, ctx: SkillContext, notes: MeetingNotes, request: Ask) -> str:
        assistant = ctx.assistant
        if assistant is None or not hasattr(assistant, "confirm_tool"):
            return KEPT  # nobody to ask, so nothing is deleted
        today = self.now().date()
        if request.kind == "delete_all":
            n = await self._call(notes.count)
            if n == 0:
                return NO_NOTES_YET
            line = CONFIRM_DELETE_ALL.format(n=n)
        elif request.kind == "delete_old":
            days = self._keep_days or OLD_DAYS
            n = await self._call(notes.count_older, self.now(), days)
            if n == 0:
                return NO_OLD_NOTES.format(days=days)
            line = CONFIRM_DELETE_OLD.format(n=n, days=days)
        else:
            found = await self._call(self._find, notes, Ask("read", request.day, request.name), today)
            if isinstance(found, str):
                return found
            meetings, day = found
            if request.day and request.name:  # "delete today's standup notes": the newest that day with that name
                meetings = [m for m in meetings if known({m.slug}, request.name)]
                if not meetings:
                    return NO_NOTES_NAME.format(name=request.name)
            meeting = meetings[-1]  # the newest of the day, like "read"
            name = meeting.topic or "meeting"
            line = CONFIRM_DELETE_ONE.format(name=name, day=day_label(day))
        confirmer = getattr(assistant, "confirmer", None)
        before = getattr(confirmer, "last_line", None)
        ok = await assistant.confirm_tool(_DELETE_TOOL, {"line": line}, Tier.STRONG)
        if not ok:
            await self._log_action(ctx, "delete_meeting_notes", 0, False, ok=False)
            return KEPT if getattr(confirmer, "last_line", None) == before else ""
        try:
            if request.kind == "delete_all":
                n = await self._call(notes.delete_all)
            elif request.kind == "delete_old":
                n = (await self._call(notes.prune, self.now(), days))[0]
            else:
                n = int(bool(await self._call(notes.delete, meeting)))
        except (OSError, StoreError, sqlite3.Error) as exc:
            log.warning("Couldn't delete meeting notes (%s)", type(exc).__name__)
            self._slugs = await self._call(notes.slugs)
            return DELETE_FAILED
        self._slugs = await self._call(notes.slugs)  # two meetings can share a name
        await self._log_action(ctx, "delete_meeting_notes", n, True)
        log.info("Deleted %d meeting notes by voice", n)
        if request.kind == "delete_all":
            return DELETED_ALL.format(n=n)
        if request.kind == "delete_old":
            return DELETED_OLD.format(n=n)
        return DELETED_ONE.format(name=name) if n else DELETE_FAILED
