"""Is the other laptop's ARVEX there right now? (#1961 review, #1996): the face is only given away to a peer that
answers.

The leader sends one signed `show_ping` over the show's link and waits at most `timeout` seconds for the follower's
`show_pong` (`LeaderLink.ask`: a socket on port 0 for that one exchange, so the leader keeps no port open). A ping
never touches the follower's remembered hello, so asking every few seconds can't spoil a show about to play. Only
the follower listens, so the follower can't ask: it counts the leader's own packets instead (`follower_heard`).
Nothing is logged here, never the key.
"""

from __future__ import annotations

import asyncio
import time

from ..skills._show_follow import ShowFollower
from ..skills._show_udp import Endpoint, LeaderLink, now_ms
from ..skills._show_wire import LinkSettings, stamp
from .face_wait import STEP

TIMEOUT = 0.8  # the same wait as the show's own peer check
HEARD_MS = round(3 * STEP * 1000)  # the leader pings every STEP s, so three missed pings mean it isn't there


async def peer_answers(cfg: LinkSettings, timeout: float = TIMEOUT, endpoint: Endpoint | None = None) -> bool:
    """The leader's check: True when the follower's ARVEX answered a ping in time."""
    try:
        reply = await LeaderLink(cfg, endpoint).ask(stamp({"type": "show_ping"}, now_ms()), "show_pong", timeout)
    except (OSError, asyncio.TimeoutError):  # no route, or ARVEX_SHOW_BIND isn't this PC's address
        return False
    return reply is not None


def follower_heard(follower: ShowFollower | None, now: int | None = None) -> bool:
    """The follower's check: True when a good packet from the leader came in the last `HEARD_MS`."""
    heard = getattr(follower, "heard_ms", None)
    now = round(time.time() * 1000) if now is None else now
    return heard is not None and now - heard <= HEARD_MS
