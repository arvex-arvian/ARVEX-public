"""Meeting notes in the assistant: starting a session, what is heard during it, and local-only mode (#1784).

New notes code that runs while a session starts or is open goes here; ending and the summary go in `notes_end.py`.
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..commands import notes_command, notes_local_only_command, stop_command
from ..notes.capture import CaptureUnavailable, RouterMicSource
from ..notes.messages import (
    LOCAL_ALREADY_OFF,
    LOCAL_ALREADY_ON,
    LOCAL_OFF,
    LOCAL_OFF_MEETING,
    LOCAL_ON,
    LOCAL_ON_MEETING,
    NOTHING_TO_HEAR,
)
from ..notes.session import (
    END_STOPPED,
    LINE_ALREADY_ON,
    LINE_ALREADY_PAUSED,
    LINE_ALREADY_RUNNING,
    LINE_NOT_ON,
    LINE_OFF,
    LINE_PAUSED,
    LINE_RESUMED,
    NotesSession,
    start_line,
)
from .types import Event

log = logging.getLogger("arvex.assistant")


class NotesSessionMixin:
    """`Assistant` methods that open a notes session and handle commands while it runs."""

    def toggle_notes(self) -> None:
        """The notes hotkey: start a notes session from idle, or stop the open one."""
        self.events.put_nowait(Event("notes"))

    async def _notes_request(self, kind: str, topic: str) -> Event | None:
        """A notes voice command heard while no session is open."""
        if kind == "start":
            return await self._start_notes(topic)
        return await self._say(LINE_NOT_ON)

    async def _start_notes(self, topic: str) -> Event | None:
        if not self.notes_enabled:
            return await self._say(LINE_OFF)
        interrupted = await self._say(start_line(topic))
        if interrupted is None:  # if the user cut in, they did not want it
            session = NotesSession(topic, self.notes_max_seconds, self._clock)
            if self.notes_runner_factory is not None and not await self._open_notes_capture(session):
                return await self._say(NOTHING_TO_HEAR)
            self.notes = session
            await self._send_notes()
            log.info("Notes session started")
            await self._toast_notes_started()
        return interrupted

    async def _open_notes_capture(self, session: NotesSession) -> bool:
        """Start hearing and transcribing for `session`. False if nothing could be opened (nothing is left open)."""
        mic = RouterMicSource()
        try:
            runner = self.notes_runner_factory(session, mic, self.notes_source, self._notes_notice, self._notes_crashed)
            await runner.start()
        except CaptureUnavailable:
            return False
        except Exception:
            log.exception("Meeting notes couldn't start")
            return False
        self._notes_runner, self._notes_mic = runner, mic
        self._apply_mute()
        self.notes_running = lambda: True
        return True

    def _notes_notice(self, text: str) -> None:
        """A source went missing or was lost: tell the user once it's quiet (a fixed line, never from Claude)."""
        task = asyncio.get_running_loop().create_task(self.say(text), name="arvex-notes-notice")
        self._notice_tasks.add(task)
        task.add_done_callback(self._notice_tasks.discard)

    def _notes_crashed(self) -> None:
        """The transcript worker died: end the session so the recording sign clears."""
        self.events.put_nowait(Event("notes_end", END_STOPPED))

    async def _send_notes(self) -> None:
        """Tell the faces (and /health) about the open session.

        started_at is epoch time (the session's own clock is monotonic) moved later by the time spent paused,
        so a running sign shows now - started_at without being told again; a paused one shows elapsed_s.
        """
        session = self.notes
        if session is None:
            return
        elapsed = session.elapsed()
        await self.hub.set_notes(True, session.paused, time.time() - elapsed, elapsed)

    async def _toast_notes_started(self) -> None:
        """One Windows pop-up, so the sign is seen even with the face hidden. Never stops the session."""
        notifier = self.skill_context.notifier
        if notifier is None:
            return
        try:
            await notifier.send_to("desktop", "ARVEX is taking notes")
        except Exception:
            log.exception("The notes pop-up failed")

    async def _handle_in_notes(self, event: Event) -> Event | None:
        """While notes run only the hotkey, the kill switch and wake-word commands do anything; the rest is ignored."""
        text = event.text.strip(" .!?,") if event.kind in ("ask", "wake") else ""
        # The stop hotkey and Stop button arrive as typed text. A bare "ARVEX, stop" stays ignored here,
        # as in any meeting; "emergency stop" or "stop everything" works. Notes keep running.
        switch = stop_command(text) if text else None
        if switch is not None:
            return await self._say(await self._kill_switch(switch))
        if event.kind == "listen":
            return await self._end_notes(END_STOPPED)
        if event.kind != "wake" or not event.text:
            return None  # no answers, no tools, no speech
        local_only = notes_local_only_command(event.text)
        if local_only is not None:
            self.notes.heard()
            return await self._say(self._set_notes_local_only(local_only, in_meeting=True))
        request = notes_command(event.text)
        if request is None:
            return None
        self.notes.heard()
        kind = request[0]
        if kind == "stop":
            return await self._end_notes(END_STOPPED)
        if kind == "start":
            return await self._say(LINE_ALREADY_ON)
        if kind == "pause":
            if self.notes.paused:
                return await self._say(LINE_ALREADY_PAUSED)
            self.notes.pause()
            await self._send_notes()
            return await self._say(LINE_PAUSED)
        if not self.notes.paused:
            return await self._say(LINE_ALREADY_RUNNING)
        self.notes.resume()
        await self._send_notes()
        return await self._say(LINE_RESUMED)

    def _set_notes_local_only(self, on: bool, in_meeting: bool = False) -> str:
        """Switch local-only mode and return the line to say."""
        if not self.notes_enabled:
            return LINE_OFF
        if on == self.notes_local_only:
            return LOCAL_ALREADY_ON if on else LOCAL_ALREADY_OFF
        self.notes_local_only = on
        log.info("Meeting notes local only: %s", "on" if on else "off")
        if on:
            return LOCAL_ON_MEETING if in_meeting else LOCAL_ON
        return LOCAL_OFF_MEETING if in_meeting else LOCAL_OFF
