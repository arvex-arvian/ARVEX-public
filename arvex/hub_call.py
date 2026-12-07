"""The call card on the face (#1358), for `UIHub`: the hub keeps the last card so a reload or a new face gets it back
in the hello (arvex/server.py), and every change goes out as one whole-card `call` message (web/call-card.js).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from .calls.card import clean_call, is_active

# The face hides an ended or booked card after 12 s (END_HIDE_MS in web/call-card.js); a margin for lag.
ENDED_CARD_SECONDS = 15.0


class HubCall:
    """show_call, hide_call, call_kept and call_shown; `call` is the last card of the call (None: no card yet)."""

    call: dict | None
    call_hidden: bool = False  # hidden by O, "hide the call card" or "clear the screen": `call` stays for "show"
    _call_ended_at: float | None = None  # monotonic() when the card turned "ended" or "booked"
    broadcast: Callable[[dict], Awaitable[None]]

    async def show_call(self, card: dict) -> bool:
        """Show or update the call card. A card the face would refuse changes nothing and gives False."""
        clean = clean_call(card)
        if clean is None:
            return False
        self.call = clean
        self.call_hidden = False
        self._call_ended_at = None if is_active(clean) else time.monotonic()
        await self.broadcast({"type": "call", **clean})
        return True

    async def hide_call(self) -> None:
        """Take the card away but keep it, so "show" brings it back and HANG UP still works.
        Also with none up: a face that reconnected may still hold one."""
        self.call_hidden = True
        await self.broadcast({"type": "call", "hide": True})

    @property
    def call_kept(self) -> dict | None:
        """The card "show" may bring back: an active call's, or an ended one only until the face would hide it."""
        if self.call is None:
            return None
        if self._call_ended_at is not None and time.monotonic() - self._call_ended_at > ENDED_CARD_SECONDS:
            return None
        return self.call

    @property
    def call_shown(self) -> dict | None:
        """The card the face shows now, as far as the backend can tell (None while hidden)."""
        return None if self.call_hidden else self.call_kept
