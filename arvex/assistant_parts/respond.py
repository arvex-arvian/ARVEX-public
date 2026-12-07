"""One reply that a new trigger may cut into, what is kept of a cut-off reply, the turn hooks and the event queue
helpers (#1855, stage 7 of #1630)."""

from __future__ import annotations

import asyncio
import logging

from ..heard import Checked
from ..skills import Turn
from ..voiceid import SpeakerCheck
from .helpers import _cancel
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class RespondMixin:
    """`Assistant` methods that run one reply and tidy the event queue around it."""

    async def _respond(self, text: str, line: str | None = None, limits: Checked | None = None,
                       speaker: SpeakerCheck | None = None, guest: bool = False) -> Event | None:
        """Think and speak, but let a new trigger (hotkey, click, typed text) cut in."""
        self._drop_stale_triggers()
        history = self._history_of(guest)
        last_before = history[-1] if history else None
        self._heard_reply = []
        self._turn_reply = ""
        speak = asyncio.create_task(self._think_and_speak(text, line, limits, speaker, guest))
        interrupt = asyncio.create_task(self.events.get())
        try:
            done, _ = await asyncio.wait({speak, interrupt}, return_when=asyncio.FIRST_COMPLETED)
            if interrupt in done:
                await _cancel(speak)
                await self.hub.stop_audio()
                await self._keep_heard_part(last_before, guest)
                return interrupt.result()
            await self._cancel_waiter(interrupt)
            speak.result()  # surface unexpected errors
            return None
        finally:  # also on shutdown, so neither task is left running
            speak.cancel()
            interrupt.cancel()

    def _after_turn(self, text: str, interrupted: Event | None) -> None:
        """Hand the owner's finished exchange to the skills (the daily log, #1120). Never raises or waits."""
        if self._turn_trigger == "internal":  # the kill-switch hotkey and button, not something the owner said
            return
        reply = " ".join(self._heard_reply) if interrupted is not None else self._turn_reply
        if self._turn_what == "brain":
            tools = tuple(getattr(self.brain, "last_turn_tools", None) or ())
        else:
            tools = (self._turn_what,)
        source = {"remote": "phone", "typed": "typed"}.get(self._turn_trigger, "voice")
        turn = Turn(text, reply, tools, source, self._turn_what)
        for skill in self.skills:
            hook = getattr(skill, "after_turn", None)
            if hook is None:
                continue
            try:
                hook(turn)
            except Exception as exc:  # noqa: BLE001 - one skill's hook never stops a turn; never the words
                log.warning("Skill %s failed after a turn (%s)", skill.name, type(exc).__name__)

    def _drop_wake_events(self) -> None:
        """Forget wake words queued while an alert played: they are most likely ARVEX's own voice."""
        kept = []
        while not self.events.empty():
            event = self.events.get_nowait()
            if event.kind != "wake":
                kept.append(event)
        for event in kept:
            self.events.put_nowait(event)

    def _history_of(self, guest: bool) -> list | None:
        """The history a turn writes to: a guest turn's own, never the owner's (#132)."""
        if guest:
            return getattr(self.brain, "guest_history", None)
        return getattr(self.brain, "history", None)

    async def _keep_heard_part(self, last_before, guest: bool = False) -> None:
        """After a cut-off reply, keep only what was spoken: on the face, and in the brain's history."""
        heard = " ".join(self._heard_reply)
        if heard:
            await self._show_partial(heard, final=True)
        history = self._history_of(guest)
        # The brain stores a turn only once its reply has streamed in full; an earlier cut stored nothing.
        if not history or history[-1] is last_before or history[-1].get("role") != "assistant":
            return
        if heard:
            history[-1] = {"role": "assistant", "content": heard + " (cut off by the user)"}
        else:
            del history[-2:]  # nothing was heard, so the question was never answered

    def _drop_stale_triggers(self) -> None:
        """Forget hotkey presses and wake words that arrived before this reply, so they don't cut it off."""
        kept = []
        while not self.events.empty():
            event = self.events.get_nowait()
            if event.kind in ("ask", "stop", "notes", "notes_end"):
                kept.append(event)
        for event in kept:
            self.events.put_nowait(event)

    async def _cancel_waiter(self, waiter: asyncio.Task) -> None:
        """Cancel an events.get() task without losing an event it already took."""
        await _cancel(waiter)
        if not waiter.cancelled():
            self.events.put_nowait(waiter.result())
