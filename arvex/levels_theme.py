"""HQ's theme-only watchers on the `/levels` feed (#1239): `/levels?only=theme` gets the theme message, nothing else.

HQ opened on this PC keeps one of these open on every tab, so its accents follow the theme the face shows. A watcher
gets the theme on screen when it connects (`last`) and again on each change (`announce`). It never gets level frames
and never counts towards `LevelFeed.active`, so the mic does no extra work for it. The theme skill
(`arvex/skills/theme.py`) owns what `last` is; this only holds the sockets. Everything runs on the event loop.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

from . import themes

log = logging.getLogger(__name__)

MAX_THEME_WATCHERS = 4  # separate from the levels cap: one per open HQ tab on this PC is plenty
SEND_TIMEOUT = 0.25  # a watcher that can't take the message this fast is dropped, so it can't slow a theme change


class ThemeWatchers:
    def __init__(self, max_watchers: int = MAX_THEME_WATCHERS, send_timeout: float = SEND_TIMEOUT) -> None:
        self.max_watchers = max_watchers
        self.send_timeout = send_timeout
        self.last: dict = themes.message(None)  # the theme on screen; the theme skill sets it at start and on changes
        self._watchers: dict[Any, Callable[[], None]] = {}  # socket -> drop (cuts the connection without waiting)

    @property
    def full(self) -> bool:
        return len(self._watchers) >= self.max_watchers

    def __len__(self) -> int:
        return len(self._watchers)

    def add(self, ws: Any, drop: Callable[[], None] = lambda: None) -> bool:
        """Start telling `ws` about theme changes. False when the cap is reached."""
        if self.full:
            return False
        self._watchers[ws] = drop
        return True

    async def remove(self, ws: Any) -> None:
        self._watchers.pop(ws, None)

    async def announce(self, message: dict) -> None:
        """Keep `message` as the theme on screen and send it to every watcher at once; one that fails is dropped."""
        self.last = message
        if not self._watchers:
            return
        text = json.dumps(message)
        watchers = list(self._watchers.items())
        results = await asyncio.gather(*(self._send(ws, text) for ws, _ in watchers))
        for (ws, drop), sent in zip(watchers, results, strict=True):
            if not sent and self._watchers.pop(ws, None) is not None:
                log.debug("Dropped an HQ theme watcher that stopped taking messages")
                drop()

    async def _send(self, ws: Any, text: str) -> bool:
        if ws.closed:
            return False
        try:
            await asyncio.wait_for(ws.send_str(text), self.send_timeout)
        except (asyncio.TimeoutError, ConnectionError, RuntimeError):
            return False
        return True
