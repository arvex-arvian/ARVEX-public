"""The wall touchscreen by voice (#1946, #2166): "calibrate the wall", "turn wall touch on", "wall touch off" and
"is wall touch on?", inside Air Control.

Off by default: `ARVEX_WALL_TOUCH=true` in .env allows it. It never opens the camera itself: Air Control has to be on
already ("turn air control on" asks for the camera as usual), and the wall touchscreen only changes what Air Control
does with the hand it sees (arvex/wall_mode.py). Calibrating and turning it on take the mouse like Air Control, so
only Dilshan's own voice starts them; turning it off or asking is harmless. A good calibration is saved
(arvex/wall_store.py), so "turn wall touch on" uses it after a restart when it was made for the same screen.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .. import wall_store
from ..airgestures import Point, Rect
from ..tools import Tier
from ..wall_mode import WallMode
from . import Skill, SkillContext, env_bool
from ._wall_touch_words import (
    ALREADY_ON,
    DISABLED,
    IS_CALIBRATING,
    IS_NOT_SET_UP,
    IS_OFF,
    IS_ON,
    NEEDS_AIR,
    NOT_CALIBRATED,
    NOT_ON,
    OFF,
    ON,
    SCREEN_GONE,
    STARTED,
    match_wall,
)

log = logging.getLogger(__name__)


class WallTouchSkill(Skill):
    name = "wall_touch"

    def __init__(self) -> None:
        self._enabled = False
        self._ctx = SkillContext()

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        self._enabled = env_bool("ARVEX_WALL_TOUCH", False)
        return True  # registered even when off, so "calibrate the wall" can say why not

    def tier_for(self, request: str) -> Tier:
        return Tier.CONFIRM if request in ("calibrate", "on") else Tier.SAFE

    def match(self, text: str) -> str | None:
        return match_wall(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        worker = _air_worker(ctx.assistant or self._ctx.assistant)
        wall = getattr(worker, "wall", None)
        if request == "ask":
            if wall is not None:
                return IS_ON if wall.state == "touch" else IS_CALIBRATING
            return IS_OFF if wall_store.load(wall_store.DEFAULT_PATH) else IS_NOT_SET_UP
        if request == "off":
            if wall is None:
                return NOT_ON
            worker.wall = None
            wall.close()
            return OFF
        if not self._enabled:
            return DISABLED
        if worker is None or not getattr(worker, "running", False):
            return NEEDS_AIR
        send = _sender(ctx.hub or self._ctx.hub, asyncio.get_running_loop())
        screen = _wall_screen(ctx.assistant or self._ctx.assistant, worker.desktop)
        rect, path = wall_store.screen_of(screen), wall_store.DEFAULT_PATH
        if request == "on":
            if wall is not None and wall.state == "touch":
                return ALREADY_ON
            saved = wall_store.load(path)
            if saved is None:
                return NOT_CALIBRATED
            if saved.screen != rect:
                return SCREEN_GONE
            worker.wall = WallMode(screen, send, corners=list(saved.corners))
            return ON

        def keep(corners: list[Point]) -> None:  # on Air Control's thread, once, after the fourth good corner
            wall_store.save(path, corners, rect)

        # Saying it again starts over: the new card's first corner replaces the old one, so no "off" in between.
        worker.wall = WallMode(screen, send, calibrated=keep)
        return STARTED


def _air_worker(assistant: Any) -> Any:
    """Air Control's running worker, or None."""
    skill = next((s for s in getattr(assistant, "skills", None) or () if getattr(s, "name", "") == "air_control"), None)
    return getattr(skill, "_worker", None)


def _wall_screen(assistant: Any, desktop: Any) -> Any:
    """The screen the wall maps to: the face's, where the calibration targets are drawn, else the main display.
    Air Control's whole desktop only when the screen layout is unknown (one screen, or not Windows)."""
    plan = getattr(getattr(assistant, "screens", None), "plan", None)
    monitors = getattr(plan, "monitors", None) or ()
    screen = getattr(plan, "face", None) or next((m for m in monitors if m.primary), None)
    if screen is None:
        log.debug("Wall touch: screen layout unknown, mapping the wall to Air Control's whole desktop")
        return desktop
    return Rect(screen.x, screen.y, screen.x + screen.width, screen.y + screen.height)


def _sender(hub: Any, loop: asyncio.AbstractEventLoop):
    """A send that works from Air Control's worker thread: the message goes to the face on the event loop."""
    tasks: set[asyncio.Task] = set()

    def done(task: asyncio.Task) -> None:
        tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("The wall card message failed (%s)", type(task.exception()).__name__)

    def spawn(message: dict) -> None:
        task = loop.create_task(hub.broadcast(message))
        tasks.add(task)
        task.add_done_callback(done)

    def send(message: dict) -> None:
        if hub is None:
            return
        try:
            loop.call_soon_threadsafe(spawn, message)
        except RuntimeError:  # the loop closed: ARVEX is quitting
            pass
    return send
