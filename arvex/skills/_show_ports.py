"""The parts the room show drives (#1719): small Protocols, so tests use fakes, and the stand-ins for a part that
isn't there. `NoScreens` when the sand can't play on this PC (the real one is `SandScreens`, `_show_screens.py`);
`NoDesk` for a show without the desk (the real one is `ShowDesk`, `_show_desk.py`). `_show_room.py` imports every
name back.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, Protocol

from ._show_link import PeerCheck

Which = Literal["wake", "sleep"]
PEER_TIMEOUT = 0.8  # the follower gets this long to answer the route check, then the leader plays solo


class ScreenRunner(Protocol):
    available: bool  # False: no runner installed, the show skips the screens

    async def peer_check(self, timeout: float = PEER_TIMEOUT) -> PeerCheck: ...

    async def play(self, show: Which, start_in_ms: int, solo: bool) -> float:
        """Start the sand and return at once; seconds until it reaches the face, 0.0 when there's none to time."""
        ...

    async def stop(self) -> None:
        """End the sand now and close its windows."""
        ...

    def busy(self) -> bool:
        """The sand is playing."""
        ...


class Lights(Protocol):
    async def scene(self, name: Which) -> None: ...


class DeskPart(Protocol):
    async def move(self, show: Which, at_bottom: Callable[[], None] | None = None) -> None:
        """The whole desk part of one show; cancellable at any await. `at_bottom`: lower first, then call it."""
        ...

    async def halt(self) -> bool:
        """/stop, never gated; True on a 200."""
        ...

    def busy(self) -> bool:
        """A show move is running, or its last press may still be moving the desk."""
        ...


class NoScreens:
    available = False

    async def peer_check(self, timeout: float = PEER_TIMEOUT) -> PeerCheck:
        return PeerCheck(False, "no screen runner")

    async def play(self, show: Which, start_in_ms: int, solo: bool) -> float:
        return 0.0

    async def stop(self) -> None:
        pass

    def busy(self) -> bool:
        return False


class NoDesk:
    """A show without the desk."""

    async def move(self, show: Which, at_bottom: Callable[[], None] | None = None) -> None:
        pass

    async def halt(self) -> bool:
        return False

    def busy(self) -> bool:
        return False
