"""Channels on this PC: the Channel protocol, the spoken alert, the face toast and the TV cards."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Protocol

from .policy import Urgency

if TYPE_CHECKING:
    from ..tvboard import TvBoard

log = logging.getLogger("arvex.notify.channels")  # one logger name for the channels, as before the split


class Channel(Protocol):
    name: str
    configured: bool

    async def send(self, text: str, urgency: Urgency) -> bool: ...


class SpokenChannel:
    """Says the alert aloud through the assistant. False if the voice or face is unavailable."""

    name = "spoken"
    configured = True

    def __init__(self, say: Callable[[str], Awaitable[bool]]) -> None:
        self._say = say

    async def send(self, text: str, urgency: Urgency) -> bool:
        try:
            return bool(await self._say(text))
        except Exception as exc:
            log.warning("Spoken alert failed: %s", type(exc).__name__)
            return False


class ToastChannel:
    """Fallback when speech is unavailable: shows the text on the face (no new package or shell call)."""

    name = "toast"
    configured = True

    def __init__(self, hub) -> None:
        self._hub = hub

    async def send(self, text: str, urgency: Urgency) -> bool:
        if not getattr(self._hub, "has_clients", False):
            return False
        try:
            await self._hub.send_transcript("system", text)
            if urgency is Urgency.URGENT:
                await self._hub.send_error(text)
            return True
        except Exception as exc:
            log.warning("Alert on the face failed: %s", type(exc).__name__)
            return False


class FaceChannel:
    """Alert cards on the TV (#84). Extra: the Notifier sends to it beside the routing chain, never instead of it."""

    name = "face"

    def __init__(self, board: TvBoard) -> None:
        self.board = board

    @property
    def configured(self) -> bool:
        return self.board.target() is not None

    async def send(self, text: str, urgency: Urgency) -> bool:
        try:
            return await self.board.alert(text, urgency is Urgency.URGENT)
        except Exception as exc:
            log.warning("Alert on the TV failed: %s", type(exc).__name__)
            return False
