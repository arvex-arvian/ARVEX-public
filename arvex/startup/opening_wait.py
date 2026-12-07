"""When the opening music may start (24 Nov, Dilshan): with the sand of the wake show, never while it is dark.

On a joined show the music waits for the sand, at most `LIMIT` seconds (the dark start is at most 60 s). The other
laptop only shows the screens, so it plays no opening music. With no show, or a solo one, it plays as before.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterable

LIMIT = 75.0


async def opening_may_play(skills: Iterable[object], limit: float = LIMIT) -> bool:
    from ..skills._show_room import room_show_of

    show = room_show_of(skills)
    if show is None or not show.settings.scenes:
        return True
    if show.follows:
        return False
    if not show.began.is_set():
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(show.began.wait(), limit)
    return True
