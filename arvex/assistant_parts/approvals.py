"""Spoken confirmations and Face ID approvals from the phone (#1786, stage 4 of #1630)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from ..hub import THINKING
from ..tools.base import Tier, Tool
from .constants import OFF
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class ApprovalsMixin:
    """`Assistant` methods that ask before a tool runs and take a phone's approval."""

    def phone_approval_allowed(self) -> bool:
        """Whether a phone may approve with Face ID now: never while voice lock is on (#14)."""
        return self._lock_mode() == "off"

    def approve_from_phone(self, confirm_id: str, phone_name: str) -> str:
        """A Face ID approval the phone server has already checked (#14): "ok" once it reaches the open question,
        "stale" when that question is closed or another is open, "refused" for anything but the CONFIRM tier,
        "locked" while voice lock is on. A direct call from the phone server, never a hub message, so no socket
        can send it."""
        if self._confirm_events is None or self.confirmer.current_id is None \
                or confirm_id != self.confirmer.current_id:
            return "stale"
        if self.confirmer.current_tier is not Tier.CONFIRM:
            return "refused"
        if not self.phone_approval_allowed():
            return "locked"
        log.info("Confirmed from phone (%s)", phone_name)
        self._confirm_events.put_nowait(Event("phone_ok"))
        return "ok"

    async def confirm_tool(self, tool: Tool, args: dict, tier: Tier, prefix: str = "") -> bool:
        """The Confirmer for the brain (#48): ask out loud, return True only for a clear yes. `prefix` is
        fixed text spoken first ("From your phone: ")."""
        if self.confirmer.pending:  # a second call is refused; it must not take over the first one's events
            return await self.confirmer(tool, args, tier, prefix=prefix)
        async with self.question_window():
            return await self.confirmer(tool, args, tier, prefix=prefix)

    @contextlib.asynccontextmanager
    async def question_window(self) -> AsyncIterator[None]:
        """While open, ARVEX's own lines are spoken and Escape, a tap and typed words come to the question; on close
        typed text goes on to be the next turn and the face goes back to thinking. Also used by the hand-over
        (#2134)."""
        if self._flush_reply is not None:
            self._flush_reply()
        self._confirm_events = asyncio.Queue()
        self._question_started = False
        try:
            yield
        finally:
            leftovers, self._confirm_events = self._confirm_events, None
            self._question_started = False
            while not leftovers.empty():  # typed text must not vanish; spent taps and Escape do
                event = leftovers.get_nowait()
                if event.kind == "ask":
                    self.events.put_nowait(event)
            self._set_mode(OFF)
            with contextlib.suppress(Exception):
                await self.hub.set_state(THINKING)
