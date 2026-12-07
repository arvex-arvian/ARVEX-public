"""Game mode and the room show (#1944): while game mode is on, the wake show plays lights only (no sand, no desk)
and the follower refuses the leader's sand, since both draw topmost windows and would fight the black ones."""

from __future__ import annotations

from collections.abc import Callable, Coroutine, Iterable
from typing import Any

from ._show_room import room_show_of


def quiet_room_show(skills: Iterable[Any], active: Callable[[], bool]) -> Coroutine[Any, Any, None] | None:
    """Hand `active` to the room show and the follower; the sand's stop to run now (in parallel), if it plays."""
    skills = list(skills)
    for skill in skills:  # the follower's hook, whether or not this PC runs a room show of its own
        follower = getattr(getattr(skill, "role", None), "follower", None)
        if follower is not None:
            follower.mode_active = active
    show = room_show_of(skills)
    if show is None:
        return None
    show.mode_active = active
    return show.stop_screens() if show.screens.busy() else None
