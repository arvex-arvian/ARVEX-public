"""Starting the face watcher (`face_wait.py`, #1996) and opening or closing this PC's face windows for it.

`start_face_wait` runs once ARVEX's windows are open at start-up, while the show's link is set up. The leader asks by
ping (`peer_answers`) and keeps pinging even when it has the face (or the route couldn't place it), so a follower
started after it hears it. A follower without the face counts the leader's packets (`follower_heard`), because only
the follower listens; one that doesn't follow the show can't hear them, so it opens no face until asked by voice. A
follower with the face has nothing to ask. `place_face` plans the screens with the solo face (or none) under the
screens' lock and opens ARVEX's windows again, the way a spoken "move to screen 2" does.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Mapping
from typing import Any

from ..skills._show_wire import link_settings
from .face_peer import follower_heard, peer_answers
from .face_route import NO_FACE, face_owner
from .face_wait import PEER_WAIT, FaceWait, watch

log = logging.getLogger("arvex")

REOPEN_PAUSE = 1.0  # lets the browser let go of its profile before the windows open again


async def place_face(assistant: Any, face: bool, pause: float = REOPEN_PAUSE) -> bool:
    """Plan this PC's screens with the solo face (or none) and open the windows again; False if they couldn't."""
    screens = assistant.screens
    screens.place_route_face((screens.solo_face or "main") if face else NO_FACE)
    close, reopen = getattr(assistant, "close_windows", None), getattr(assistant, "open_windows", None)
    if not callable(close) or not callable(reopen):
        return True  # no face window here (--no-browser): the plan is all there is
    try:
        await asyncio.to_thread(close)
        await asyncio.sleep(pause)
        await asyncio.to_thread(reopen, wait_sand=False)  # no wake show plays now, so no sand ever comes (#2010)
    except Exception as exc:  # noqa: BLE001 - one failed window move never stops ARVEX
        log.warning("Wake show: couldn't %s the face window (%s)", "open" if face else "close", type(exc).__name__)
        return False
    return True


def peer_wait(env: Mapping[str, str] = os.environ) -> float:
    raw = env.get("ARVEX_SHOW_PEER_WAIT", "").strip()
    try:
        return max(0.0, float(raw)) if raw else PEER_WAIT
    except ValueError:
        log.warning("Wake show: ARVEX_SHOW_PEER_WAIT isn't a number, so the face waits %.0f s", PEER_WAIT)
        return PEER_WAIT


async def start_face_wait(assistant: Any, env: Mapping[str, str] = os.environ) -> asyncio.Task | None:
    """Start the watcher while the route placed the face (`screens.route_face`); sets `assistant.face_wait`.
    The leader pings whenever the link is set up, also when the route couldn't place the face here, so a follower
    waiting for it never opens a second face."""
    route_face = getattr(getattr(assistant, "screens", None), "route_face", "")
    cfg, _ = link_settings(env)
    if cfg is None or (not route_face and cfg.role != "leader"):
        return None
    wait = FaceWait(await asyncio.to_thread(face_owner), route_face != NO_FACE, peer_wait(env))
    wait.place = lambda face: place_face(assistant, face)
    if route_face:
        assistant.face_wait = wait
    if cfg.role == "leader":
        def ask() -> Awaitable[bool]:
            return peer_answers(cfg)
    elif route_face == NO_FACE:
        follower = _follower(getattr(assistant, "skills", None))
        if follower is None:  # it can't hear the leader, so waiting could only end in a second face
            log.info("Wake show: this PC doesn't follow the show, so it can't hear %s's ARVEX and opens no face; "
                     "say \"show your face here\" to open it", wait.owner)
            return None

        async def ask() -> bool:
            return follower_heard(follower)
    else:
        return None  # the follower with the face: nothing to ask, and the leader's pings come to it
    task = asyncio.create_task(watch(wait, ask, wait.place, cfg.role == "leader"), name="arvex-face-wait")
    task.add_done_callback(_log_failure)
    return task


def _follower(skills: Any) -> Any:
    """The room show's `ShowFollower` on this PC, or None when it doesn't follow (it can't draw the sand)."""
    skill = next((s for s in skills or () if getattr(s, "name", "") == "room_show"), None)
    return getattr(getattr(skill, "role", None), "follower", None)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Wake show: the face watcher stopped (%s)", type(task.exception()).__name__)
