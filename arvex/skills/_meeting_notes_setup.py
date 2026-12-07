"""Saved meeting notes: setup, the start-up prune, the action log, closing and the save callbacks, as a mixin of
`MeetingNotesSkill`. Split from meeting_notes.py (#1748)."""

from __future__ import annotations

import asyncio
import logging

from ..notes.store import MeetingNotes, SavedMeeting
from ..store import Store, StoreError
from ..tools import Tier
from . import SkillContext
from ._meeting_notes_text import Ask
from ._meeting_notes_tool import _DELETES

log = logging.getLogger("arvex.skills.meeting_notes")  # the name it logged under before the split (#1748)


class _SetupMixin:
    """`setup`, `close`, the worker thread and the action log of `MeetingNotesSkill`."""

    def setup(self, ctx: SkillContext) -> bool:
        settings = ctx.settings
        if settings is None:
            return False
        if not getattr(settings, "notes_enabled", True):
            self._off = True  # stay loaded, so "what did I promise today?" hears notes are off, not Claude
            return True
        try:
            store = Store(settings.db_path)
            self.notes = MeetingNotes(store, settings.db_path.parent / "meetings")
            self._slugs = self.notes.slugs()
        except (StoreError, OSError) as exc:
            log.warning("Saved meeting notes are off: %s", type(exc).__name__)
            return False
        self._keep_days = max(0, int(getattr(settings, "notes_keep_days", 0) or 0))
        self._start_prune(ctx, self._keep_days)
        return True

    def _start_prune(self, ctx: SkillContext, keep_days: int) -> None:
        """Start-up prune on the worker thread: never waits, never delays the greeting. ``keep_days`` 0 (the
        default) deletes no notes, only debug audio older than a day."""
        notes = self.notes
        if notes is None:
            return
        job = self._worker.submit(notes.prune, self.now(), keep_days)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        def done(job) -> None:
            if job.cancelled():
                return
            if job.exception() is not None:
                log.warning("Pruning old meeting notes failed (%s)", type(job.exception()).__name__)
                return
            removed, wavs = job.result()
            if removed or wavs:
                log.info("Pruned %d old meeting notes and %d audio files", removed, wavs)
            if removed and loop is not None and not loop.is_closed():
                loop.call_soon_threadsafe(self._log_soon, ctx, "prune_meeting_notes", removed, None)

        job.add_done_callback(done)

    def _log_soon(self, ctx: SkillContext, tool: str, n: int, confirmed: bool | None) -> None:
        asyncio.ensure_future(self._log_action(ctx, tool, n, confirmed))

    async def _log_action(self, ctx: SkillContext, tool: str, n: int, confirmed: bool | None,
                          ok: bool = True) -> None:
        """One action-log line: what happened and how many notes. Never a topic, slug or file name."""
        actions = getattr(ctx.assistant, "actions", None)
        if actions is None:
            return
        await actions.record(source="voice" if confirmed is not None else "startup", tool=tool,
                             args={"count": n}, tier=Tier.STRONG.value,
                             decision="allowed" if ok else "declined", confirmed=confirmed,
                             how="voice" if confirmed is not None else "n/a", ok=ok,
                             result=f"{n} notes deleted" if ok else "nothing deleted", trusted=True)

    def tier_for(self, request: Ask) -> Tier:
        return Tier.STRONG if request.kind in _DELETES else Tier.SAFE

    async def close(self) -> None:
        notes, self.notes = self.notes, None
        if notes is not None:
            await asyncio.get_running_loop().run_in_executor(self._worker, notes.store.close)
        self._worker.shutdown(wait=False)

    async def _call(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self._worker, fn, *args)

    # --- saving (save_meeting itself stays in meeting_notes.py) ---

    def _saved(self, saved: SavedMeeting | None) -> None:
        if saved is not None:
            self._slugs.add(saved.slug)  # "open my <name> notes" finds it without a restart
            log.info("Meeting notes saved (%d action items)", saved.action_items)

    def _saved_late(self, job: asyncio.Future) -> None:
        if job.cancelled():
            return
        if job.exception() is not None:
            log.warning("Couldn't save the meeting notes (%s)", type(job.exception()).__name__)
            return
        self._saved(job.result())
