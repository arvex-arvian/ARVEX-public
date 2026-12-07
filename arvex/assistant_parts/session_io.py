"""What a guided session sees of the assistant."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..audio import SAMPLE_RATE
from ..commands import stop_command
from ..skills import Heard
from .constants import MIN_SESSION_CLIP
from .types import Event

if TYPE_CHECKING:
    from ..assistant import Assistant


class _SessionIO:
    """What a guided session sees of the assistant: its own lines, listen turns and the face card."""

    def __init__(self, assistant: Assistant) -> None:
        self._a = assistant
        self.event: Event | None = None  # a kill-switch line heard during the session, run afterwards

    async def say(self, line: str) -> bool:
        interrupted = await self._a._respond("", line)  # ARVEX's own line: never sent to Claude or kept as history
        if interrupted is None or interrupted.kind not in ("stop", "barge", "ask"):
            return True  # another hotkey (notes, listen) is ignored during a session
        # an "ask" that isn't a kill-switch phrase is dropped on purpose: the owner's words are not a command here
        if interrupted.kind == "ask" and stop_command(interrupted.text) is not None:
            self.event = interrupted
        return interrupted.kind == "ask" and self.event is None

    async def listen(self, timeout: float) -> Heard:
        heard = await self._a._hear(timeout, detail="guide")
        if heard.text and stop_command(heard.text) is not None:  # a kill switch still works
            self.event = Event("ask", heard.text)
            return Heard(stopped=True, event=self.event)
        if heard.audio is not None and heard.audio.size < MIN_SESSION_CLIP * SAMPLE_RATE:
            return Heard(stopped=heard.stopped)  # a click or a cough is silence
        return heard

    async def show(self, card: dict | None) -> None:
        await self._a.hub.show_guide(card)
