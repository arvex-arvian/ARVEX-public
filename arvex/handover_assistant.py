"""The hand-over (#1037) wired to the assistant's voice, ears and face (#2134).

`handover_for(assistant)` gives a `Handover` that speaks and listens the way a spoken confirmation does
(`_ConfirmIO`), shows its card through the hub, and reads the real desktop (`handover_windows`, read-only). It is
None off Windows, before the assistant exists, or with no hub, and then the caller sends its input as before.

Every ARVEX step that sends real mouse or keyboard input goes through it; tests/test_handover_steps.py lists the
input senders and fails when a new one appears without the hand-over (or a written reason it needs none).

The take runs inside a question window, the same one a spoken confirmation opens (`Assistant.confirm_tool`): only
while it is open does the speaker play a line of ARVEX's own, and only then do Escape, a tap and typed words come to
the question instead of the next turn. `stopped()` reads that window, so Escape or "stop" ends the step.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from .confirm import ESCAPE, PHONE, SPEECH, TAP, TYPED
from .handover import Handover

log = logging.getLogger(__name__)

HEAR_SECONDS = 5.0  # for "Shall I carry on?"


class _Voice:
    def __init__(self, io: Any, assistant: Any = None) -> None:
        self.io, self.assistant = io, assistant

    @asynccontextmanager
    async def window(self) -> AsyncIterator[None]:
        """The question window for the whole take (`Assistant.question_window`, the one a spoken confirmation opens,
        so the face leaves "listening" afterwards); one already open is used as it is."""
        a = self.assistant
        if a is None or getattr(a, "_confirm_events", None) is not None or not hasattr(a, "question_window"):
            yield
            return
        async with a.question_window():
            yield

    def stopped(self) -> bool:
        """True when Escape or "stop" came in since the last look (typed text goes on to be the next turn)."""
        take = getattr(self.io, "_next", None)
        while take is not None and (heard := take()) is not None:
            if heard.kind == ESCAPE or (heard.kind == TYPED and heard.text.strip(" .!").lower() == "stop"):
                return True
        return False

    async def say(self, line: str) -> None:
        await self.io.say(line)

    async def ask(self, line: str) -> str:
        """The answer as text: a tap or the phone's OK is a yes, Escape is a stop, silence or a failure is ""."""
        heard = await self.io.ask(line)
        if heard.kind not in (TAP, PHONE, ESCAPE, TYPED):
            heard = await self.io.hear(HEAR_SECONDS)
        if heard.kind in (TAP, PHONE):
            return "yes"
        if heard.kind == ESCAPE:
            return "stop"
        return heard.text if heard.kind in (SPEECH, TYPED) else ""


def handover_for(assistant: Any, desktop: Any = None, io: Any = None) -> Handover | None:
    """A Handover for this assistant, or None when there is no screen to hand over (the input goes as before)."""
    hub = getattr(assistant, "hub", None)
    if assistant is None or hub is None:
        return None
    if desktop is None:
        from .handover_windows import desktop as windows_desktop

        desktop = windows_desktop()
        if desktop is None:
            return None
    if io is None:
        from .assistant_parts.confirm_io import _ConfirmIO

        io = _ConfirmIO(assistant)
    voice = _Voice(io, assistant)
    return Handover(desktop, voice.say, voice.ask, hub.broadcast, window=voice.window, stopped=voice.stopped)
