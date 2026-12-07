"""The room show's desk part on a leader with no desk (#2135): ask the laptop that has it, over the signed link.

The leader checks its own gates first (the permission gate, tools not paused, `desk_press` allowed: `why_not` with
the bridge check left out, as the bridge is on the other laptop), then asks for one preset: M4 for a wake, M1 for
a sleep. Only that preset goes across, so a remote wake is M4 alone: no lowering first and no unlock press (#1977),
and the dark wake is not timed to the desk (its screens clear once the owner has answered, not at the bottom).
The owner applies its own gates again before anything moves.

The owner answers as soon as the move is under way. Any answer but "no" (no answer too: the ask may have arrived)
keeps the desk `busy()` for `STOP_WINDOW`, so a stop in that time always crosses. An ask that never went out (this
PC's link isn't open) leaves it not busy, so a plain "stop" then does what it always did.
"""

from __future__ import annotations

import logging
from typing import Any

from ._show_desk_rules import why_not

log = logging.getLogger("arvex.room_show")

REMOTE = object()  # stands in for the bridge in why_not: the bridge is on the other laptop


async def remote_move(desk: Any, show: str, brain: Any, tool: Any) -> None:
    """Ask the peer for the show's preset; logs what happened. Never raises for a peer that isn't reached."""
    why = why_not(REMOTE, brain, tool)
    if why:
        log.info("Room show: desk part skipped (%s)", why)
        return
    preset = "m1" if show == "sleep" else "m4"
    desk._moving = True
    try:
        moved = await desk.peer.ask_move(preset)
    finally:
        desk._moving = False
    if moved or (moved is None and desk.peer.sent):
        desk._last_press = desk._clock()  # a plain "stop" soon after still stops it, on the other laptop
    log.info("Room show: asked the desk's laptop for %s: %s", preset.upper(),
             "moving" if moved else "not reached" if moved is None else "it said no")


async def remote_halt(desk: Any) -> bool:
    """Ask the peer to stop; True when it took the stop."""
    desk._last_press = None
    return bool(await desk.peer.ask_stop())
