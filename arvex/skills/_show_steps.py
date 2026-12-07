"""The room show's switches, and one capped outside step (lights scene, face cue, push) that can fail alone."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from ._show_link import PeerCheck
from ._show_ports import PEER_TIMEOUT

log = logging.getLogger("arvex.room_show")

STEP_TIMEOUT = 3.0  # a safety cap on any one outside step (lights scene, play, push)


@dataclass
class ShowSettings:
    scenes: bool = False  # ARVEX_SCENES: the wake/sleep show
    desk: bool = False  # ARVEX_SHOW_DESK: the desk part


async def try_step(step: Callable[[], Awaitable[Any]], failed: str) -> None:
    try:
        await asyncio.wait_for(step(), STEP_TIMEOUT)
    except Exception as exc:  # never the words, only the type
        log.warning("Room show: %s (%s)", failed, type(exc).__name__)


async def ask_peer(screens: Any) -> PeerCheck:
    """Does the other PC join this show? Asked again while nothing answers, as often as the screens want."""
    check = PeerCheck(False, "follower unreachable")
    for _ in range(getattr(screens, "peer_tries", 1)):
        try:
            check = await asyncio.wait_for(screens.peer_check(PEER_TIMEOUT), PEER_TIMEOUT + 0.5)
        except Exception as exc:
            check = PeerCheck(False, "follower unreachable")
            log.debug("Room show: the route check raised %s", type(exc).__name__)
        if check.ok or check.reason != "follower unreachable":
            break
    return check
