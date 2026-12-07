"""Meeting notes in the assistant: ending a session, the spoken summary and saving it (#1784).

New notes code for the end of a session goes here; starting one and what is heard during it go in `notes_session.py`.
"""

from __future__ import annotations

import asyncio
import logging

from ..hub import THINKING
from ..notes.messages import SAVE_FAILED
from ..notes.session import END_LINES, NotesSession
from ..notes.summarize import MeetingSummary, summarize
from ..notes.summarize import spoken as spoken_summary_text
from ..notes.transcribe import TranscriptLine
from .types import Event

log = logging.getLogger("arvex.assistant")


class NotesEndMixin:
    """`Assistant` methods that end a notes session, read the summary out and save the meeting."""

    async def _end_notes(self, reason: str) -> Event | None:
        """Say why the session ended, close it and go back to idle."""
        runner = self._notes_runner
        if runner is not None:  # nothing is recorded after "stop", and not while the stop line plays
            self._notes_mic = None
            self._apply_mute()
            await runner.stop_capture()
        try:
            interrupted = await self._say(END_LINES[reason])
        finally:
            session, self.notes = self.notes, None
            await self.hub.set_notes(False)
            lines = await self._close_notes_runner()
        if session is not None:
            log.info("Notes session ended (%s)", reason)
            summary_interrupt = await self._on_notes_ended(session, reason, lines, speak=interrupted is None)
            return interrupted or summary_interrupt
        return interrupted

    async def _close_notes_runner(self) -> list[TranscriptLine]:
        """Finish the transcript (bounded by DRAIN_SECONDS) and let go of the runner. Never raises."""
        runner, self._notes_runner, self._notes_mic = self._notes_runner, None, None
        self._apply_mute()
        self.notes_running = lambda: False
        if runner is None:
            return []
        try:
            return list(await runner.stop())
        except Exception:
            log.exception("Meeting notes couldn't finish the transcript")
            return list(runner.lines)

    async def _on_notes_ended(self, session: NotesSession, reason: str, lines: list[TranscriptLine],
                              speak: bool = True) -> Event | None:
        """Summarise the meeting and read it out. Returns the event that cut into the spoken summary, if any.

        Thinking while the summary is made, then speaking. It is kept in RAM even if it was not spoken.
        """
        if self.notes_runner_factory is None:
            return None  # nothing was transcribed, so there is nothing to summarise
        await self.hub.set_state(THINKING)
        summary = await summarize(lines, getattr(self.brain, "client", None), self.summary_model,
                                  topic=session.topic, local_only=self.notes_local_only)
        said = spoken_summary_text(summary, session.topic)
        self._last_meeting = (summary, said)
        saving = asyncio.create_task(self._meeting_done(session, reason, lines, summary))  # on disk while it is read
        cut_in = await self._respond("", said) if speak else None  # raw: a "stop" counts as cut in here
        failed = await saving
        if failed and speak and cut_in is None:
            return await self._say(SAVE_FAILED)  # the summary was heard in full; the log line is enough otherwise
        return None if cut_in is not None and cut_in.kind == "stop" else cut_in

    async def _meeting_done(self, session: NotesSession, reason: str, lines: list[TranscriptLine],
                            summary: MeetingSummary) -> bool:
        """Save the finished meeting (the meeting_notes skill does it). True if the save failed.

        Never raises: a full disk or a locked file is one log line, and the summary stays in RAM.
        """
        saver = next((s for s in self.skills if hasattr(s, "save_meeting")), None)
        if saver is None:
            return False
        try:
            await saver.save_meeting(session, lines, summary, self.notes_local_only)
        except Exception as exc:  # the error text can name a path; the transcript is never in it
            log.warning("Couldn't save the meeting notes (%s)", type(exc).__name__)
            return True
        return False
