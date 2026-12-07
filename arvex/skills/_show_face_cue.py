"""The waking face's sand cue for the room show (#1719, #2213), sent by `RoomShowSkill._cue` as the sand starts.

The face window gets the existing `sand` message: its own sand into the head at the moment the overlay's sand
reaches the face, or a bare `sand` (form now). It draws its own sand only when the overlay forms the face on the
face window's screen (`SandScreens.face_rect`). When the overlay forms the face on another screen, or on none of
this PC's, the face window still waits for the sand: it gets the bare `sand` when the sand arrives, not at once.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

log = logging.getLogger("arvex.room_show")


class FaceCue:
    """One cue at a time: a newer cue, or `cancel()`, drops a bare `sand` still waiting for the sand."""

    def __init__(self) -> None:
        self._late: asyncio.Task | None = None

    async def send(self, hub: Any, screens: Any, overlay: tuple | None, seconds: float) -> None:
        """`screens` is ARVEX's `Screens` (None: no face plan), `overlay` where the overlay forms the face (None:
        not known, as before #2213) and `seconds` when the sand reaches it (0.0: form now)."""
        self.cancel()
        to_ms = round((time.time() + seconds) * 1000)
        sweep = screens.face_cue(to_ms) if screens is not None and seconds > 0 else None
        if sweep is not None and overlay is not None and tuple(sweep["rect"]) != tuple(overlay):
            self._late = asyncio.create_task(_bare_later(hub, seconds), name="arvex-room-show-face-cue")
            return
        await hub.broadcast({"type": "sand", **sweep} if sweep else {"type": "sand"})

    def cancel(self) -> None:
        late, self._late = self._late, None
        if late is not None:
            late.cancel()


async def _bare_later(hub: Any, seconds: float) -> None:
    await asyncio.sleep(seconds)
    try:
        await hub.broadcast({"type": "sand"})
    except Exception as exc:  # as the other show steps: log the type, never an unread task error
        log.warning("Room show: could not cue the face (%s)", type(exc).__name__)
