"""Waiting for one whole turn (the phone's /api/ask, #191), split out of `arvex/hub.py` (#1731).

`from arvex.hub import TurnResult, TurnResults` keeps working.
"""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field


@dataclass
class TurnResult:
    reply: str
    actions: list[dict] = field(default_factory=list)


class TurnResults:
    """The bridge for a caller that waits for one whole turn (the phone's /api/ask, #191).

    The caller opens a turn and tags its ask with the id. The assistant adds the phone actions the turn
    proposes and finishes it with the spoken reply. A turn nobody tagged (the PC mic, the phone's socket)
    has no id, so nothing it does can land in someone else's result.
    """

    MAX_OPEN = 4  # a stuck caller can't pile these up

    def __init__(self) -> None:
        self._open: dict[str, tuple[asyncio.Future[TurnResult], list[dict]]] = {}

    def open(self) -> tuple[str, asyncio.Future[TurnResult]]:
        if len(self._open) >= self.MAX_OPEN:
            raise RuntimeError("too many open turns")
        turn = secrets.token_urlsafe(8)
        future: asyncio.Future[TurnResult] = asyncio.get_running_loop().create_future()
        self._open[turn] = (future, [])
        return turn, future

    def is_open(self, turn: object) -> bool:
        return isinstance(turn, str) and turn in self._open

    def add_action(self, turn: str | None, action: dict) -> bool:
        """False if `turn` is empty, unknown or already finished (so the action is not collected)."""
        if not turn or turn not in self._open:
            return False
        self._open[turn][1].append(action)
        return True

    def finish(self, turn: str, reply: str) -> None:
        """Resolve the turn once; later calls do nothing."""
        entry = self._open.pop(turn, None)
        if entry is not None and not entry[0].done():
            entry[0].set_result(TurnResult(reply, entry[1]))

    def drop(self, turn: str) -> None:
        """The waiter gave up (timeout or disconnect): forget the turn."""
        entry = self._open.pop(turn, None)
        if entry is not None and not entry[0].done():
            entry[0].cancel()
