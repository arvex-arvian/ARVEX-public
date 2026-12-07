"""The wake/sleep room show and its two voice switches (#1719).

"ARVEX, turn the wake show on/off" and "turn desk moves on/off" change `ARVEX_SCENES` and `ARVEX_SHOW_DESK` and
are kept in `data/room_show.json`, so they stay after a restart. Both are off by default (`config.d/210-room-show`).
The show itself is `RoomShow` (`_show_room.py`): ARVEX's start-up, waking and sleeping call it (`room_show_of`).
No Claude call, no network of its own: the lights go through the lights skill, the desk through the desk
skill's bridge (`ShowDesk`, part B) and the sand through an overlay child on this PC's screens (`SandScreens`,
part C1, `ARVEX_SHOW_HOST`), joined by the other laptop over the signed link when `ARVEX_SHOW_ROLE` is set
(part C2, `_show_roles.py`). `stop_now` stops a desk move first, as the desk skill does for its own, and ends the sand.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from pathlib import Path

from ..tools import Tier
from ..watch.office_state import save_atomic
from ..window_front import bring_to_front, used_since
from . import Skill, SkillContext, _predark, _show_saved, env_bool, env_str, strip_fillers
from ._desk_peer_setup import attach as attach_desk_peer
from ._desk_peer_setup import follow_switch as follow_desk_peer
from ._desk_words import desk_stop_words
from ._show_dark_lead import dark_wake
from ._show_desk import ShowDesk
from ._show_face_cue import FaceCue
from ._show_lights import SkillLights
from ._show_roles import FollowerRole, build_screens
from ._show_room import RoomShow, ShowSettings
from ._show_saved import joined_show_on, read_saved  # noqa: F401
from .desk import STOPPED, UNREACHABLE

PIN_AGAIN_S = (1.5, 4.0)  # PRIVATE, 23 Nov: its side screens weren't open yet when the wake show began
FRONT_AFTER_S = 5.0  # after the sand ends: the face has formed, ARVEX's windows stop being pinned on top
USE_POLL_S = 0.2  # the follower's windows stay pinned until a key or click here
log = logging.getLogger(__name__)

_WHAT = r"(?P<what>(?:the )?(?:wake|wake up|room|sand) show|(?:the )?desk (?:moves?|movements?|part))"
_ON_FIRST = re.compile(rf"(?:turn|switch) (?P<on>on|off) {_WHAT}")
_ON_LAST = re.compile(rf"(?:turn|switch) {_WHAT} (?P<on>on|off)")
_MAX_WORDS = 8

SHOW_ON, SHOW_OFF = "Wake show on.", "Wake show off."
DESK_ON, DESK_OFF = "Desk moves on.", "Desk moves off."
SAVE_FAILED = "I couldn't save that, so nothing changed."


class RoomShowSkill(Skill):
    name = "room_show"

    def __init__(self, show: RoomShow | None = None, settings_file: Path | None = None) -> None:
        self.settings_file, self.settings = settings_file or _show_saved.SETTINGS_FILE, ShowSettings()
        self.show = show
        self.role: FollowerRole | None = None  # set on the follower laptop (ARVEX_SHOW_ROLE=follower)
        self._holding: asyncio.Task | None = None
        self._ctx, self._face_cue = SkillContext(), FaceCue()

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        saved = read_saved(self.settings_file)
        self.settings.scenes = saved.get("scenes", env_bool("ARVEX_SCENES", False))
        self.settings.desk = saved.get("desk", env_bool("ARVEX_SHOW_DESK", False))
        if self.show is None:
            host = env_str("ARVEX_SHOW_HOST", "").strip().lower()
            screens, self.role = build_screens(os.environ, host, lambda: self.settings.scenes, self._cue,
                                               self._web_sand, self._hold_black)
            self.show = RoomShow(screens, SkillLights(ctx), ShowDesk(ctx), self.settings, self._push, self._cue)
            attach_desk_peer(self.show.desk, ctx, os.environ, self.settings)  # the desk on the other laptop (#2135)
            self.show.hold, self.show.follows = self._hold_black, self.role is not None
            if self.role is None:
                self.show.dark = dark_wake(screens, self.show.lights.off)
        else:
            self.show.settings = self.settings
        if self.role is not None and self.settings.scenes:
            self.role.switch_soon(True)
        return True

    def tier_for(self, request: object) -> Tier:
        """Turning the show off is harmless; turning it (or the desk) on is the owner's call."""
        return Tier.CONFIRM if request in (("scenes", True), ("desk", True)) else Tier.SAFE

    def match(self, text: str) -> tuple[str, bool] | None:
        t = strip_fillers(text, ("can you", "could you", "now"))
        if not t or len(t.split()) > _MAX_WORDS:
            return None
        m = _ON_FIRST.fullmatch(t) or _ON_LAST.fullmatch(t)
        if m is None:
            return None
        what, on = m["what"], m["on"] == "on"
        return ("desk" if "desk" in what else "scenes", on)

    async def run(self, ctx: SkillContext, request: tuple[str, bool]) -> str:
        field, on = request
        if getattr(self.settings, field) == on:
            return _lines(field, on)
        try:
            await asyncio.to_thread(self._save, field, on)
        except OSError as exc:
            log.warning("Couldn't save the room show switch (%s)", type(exc).__name__)
            return SAVE_FAILED
        setattr(self.settings, field, on)
        await follow_desk_peer(self.show, ctx, os.environ, self.settings)
        if field == "scenes" and self.role is not None:
            await self.role.switch(on)  # the follower listens for the leader only while the show is on
        if field == "scenes" and not on and self.show is not None:
            await self.show.stop()  # on the leader this also clears DILSHAN
        elif field == "desk" and not on and self.show is not None:
            await self.show.stop_desk()  # "desk moves off" also stops one under way
        return _lines(field, on)

    async def stop_now(self, text: str | None) -> str | None:
        """Stop the show's desk move at once: for the Stop button and the kill switch (None), or any stop said
        while the desk may still be moving from the show. None when the show wasn't moving it. The sand ends too,
        for those and for any stop said while it plays; what is said stays the desk's line or the usual stop."""
        if self.show is None or (text is not None and desk_stop_words(text) is None):
            return None
        stopped = await self.show.stop_desk()  # the desk first: its /stop must never wait on the windows
        if stopped is None and (peer := getattr(self.show.desk, "peer", None)) is not None:
            stopped = await peer.stop_here()  # any move on this PC's shared desk, the other laptop's too
        if text is None or self.show.screens.busy():
            await self.show.stop_screens()
        if stopped is None:
            return None  # a plain "stop" at other times does what it always did
        return STOPPED if stopped else UNREACHABLE

    def _save(self, field: str, on: bool) -> None:
        data = {"v": 1, "scenes": self.settings.scenes, "desk": self.settings.desk, field: on}
        save_atomic(self.settings_file, json.dumps(data))

    async def _push(self, text: str) -> None:
        notifier = self._ctx.notifier
        if notifier is not None:
            await notifier.notify(text)

    def _hold_black(self, on: bool) -> None:
        """The side screens (they ask /health) stay black until the sand, so no landscape shows before it (#2010)."""
        if self._ctx.hub is not None:
            self._ctx.hub.sand_hold = on

    def _web_sand(self, sweep: dict) -> None:
        """The side screens play ARVEX's own sand (#1976): they pick the new sweep up from /health. ARVEX's windows
        stay on top for the show, then stay in front without being pinned (Dilshan: other windows came over them)."""
        if self._ctx.hub is not None:
            self._ctx.hub.sand, self._ctx.hub.sand_hold = sweep, False
        _predark.release()  # also when there was no dark start
        bring_to_front(True)
        loop = asyncio.get_running_loop()
        for later in PIN_AGAIN_S:  # side screens still opening at the wake are pinned once they're up
            loop.call_later(later, bring_to_front, True)
        left = max(0.0, (sweep["to"] - time.time() * 1000) / 1000) + FRONT_AFTER_S
        wait = max(left, PIN_AGAIN_S[-1] + 0.5)
        if self.role is None:
            loop.call_later(wait, bring_to_front, False)
            return
        if self._holding is not None:
            self._holding.cancel()
        self._holding = asyncio.create_task(self._hold(wait), name="arvex-room-show-hold")

    async def _hold(self, wait: float) -> None:
        """The follower only shows ARVEX: its windows stay pinned (over the taskbar and pop-ups) after the show, until
        someone presses a key or clicks on this PC."""
        await asyncio.sleep(wait)
        used_since(float("inf"))  # what was pressed before now doesn't count
        began = time.monotonic()
        while not used_since(began):
            await asyncio.sleep(USE_POLL_S)
        bring_to_front(False)

    async def _cue(self, seconds: float) -> None:
        """Tell the waking face when the sand reaches it (the existing `sand` message), or to form now (0.0)."""
        screens, hub = getattr(self._ctx.assistant, "screens", None), self._ctx.hub
        if hub is None:
            return
        if not getattr(hub, "has_clients", True):  # at start-up the face may still be connecting
            with contextlib.suppress(asyncio.TimeoutError):  # no face on this PC (the follower)
                await asyncio.wait_for(hub.connected.wait(), 2.0)
        local = getattr(getattr(self.show, "screens", None), "local", getattr(self.show, "screens", None))
        await self._face_cue.send(hub, screens, getattr(local, "face_rect", None), seconds)  # #2213

    async def close(self) -> None:
        self._face_cue.cancel()
        await follow_desk_peer(self.show, self._ctx, os.environ, None)
        if self._holding is not None:
            self._holding.cancel()
        if self.role is not None:
            await self.role.close()
        if self.show is not None:
            await self.show.stop()
            if self.show.dark is not None:
                await self.show.dark.close()


def _lines(field: str, on: bool) -> str:
    return (SHOW_ON if on else SHOW_OFF) if field == "scenes" else (DESK_ON if on else DESK_OFF)
