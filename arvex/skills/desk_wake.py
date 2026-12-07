"""The desk by itself, and its voice switches (#1666): up when ARVEX comes out of sleep, down when it goes to sleep.

"turn on desk up on wake" / "turn it off", "turn on desk down on sleep", "desk up on wake preset 3" and "is desk up
on wake on?" change the two settings, kept in `data/desk_wake.json` so they stay after a restart. Both are off by
default (`config.d/160-desk.env`). Turning one on asks a spoken yes first; turning one off never asks.
The move itself is `DeskAuto` (`_desk_wake.py`): the hooks in `sleep_say.py` call it, it sends one preset (a wake
tap, then the preset tap) through the desk skill (`DeskSkill.press_preset`, same bridge, gate and action log) in a
background task.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT
from ..tools import Tier, Tool, ToolContext, ToolResult
from ..watch.office_state import save_atomic
from . import Skill, SkillContext, env_bool, strip_fillers
from ._desk_wake import DeskAuto, DeskAutoSettings, Which
from ._desk_wake_store import env_cooldown, env_preset, read_saved
from ._desk_wake_words import MAX_WORDS, NUMBERS, ON_FIRST, ON_LAST, PRESET, STATUS, which_of
from ._desk_words import desk_stop_words
from ._show_ports import NoDesk
from ._show_room import room_show_of

log = logging.getLogger(__name__)

SETTINGS_FILE = PROJECT_ROOT / "data" / "desk_wake.json"
_IT_WINDOW = 120.0  # seconds in which "turn it off" still means the setting just talked about

NOT_SET = "The desk isn't set up yet."
SAVE_FAILED = "I couldn't save that, so nothing changed."
NOT_ASKED = "Okay, I've left it as it was."
NO_GATE = "I can't do that just now."
_NAMES = {"wake": "Desk up on wake", "sleep": "Desk down on sleep"}


class DeskAutoSwitchTool(Tool):
    """Only for the gate's question and the action log: never registered with the brain."""

    name = "desk_wake_switch"
    description = "Let ARVEX move the standing desk by itself when it wakes or sleeps."
    tier = Tier.CONFIRM
    untrusted = False

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise NotImplementedError("the desk_wake skill switches this itself")

    def describe(self, args: dict) -> str | None:
        if args.get("which") == "sleep":
            return "move the standing desk down by itself whenever I go to sleep"
        return "move the standing desk up by itself whenever I wake"


class DeskAutoSkill(Skill):
    name = "desk_wake"
    order = 30  # before the desk skill (40), so its words are never read as a desk command

    def __init__(self, settings_file: Path | None = None, clock=time.monotonic) -> None:
        self.settings_file = settings_file or SETTINGS_FILE
        self.settings = DeskAutoSettings()
        self.mover: DeskAuto | None = None
        self._ctx = SkillContext()
        self._tool = DeskAutoSwitchTool()
        self._clock = clock
        self._last: tuple[Which, float] | None = None  # the setting just talked about, for "turn it off"

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        s, saved = self.settings, read_saved(self.settings_file)
        s.wake = saved.get("wake", env_bool("ARVEX_DESK_UP_ON_WAKE", False))
        s.sleep = saved.get("sleep", env_bool("ARVEX_DESK_DOWN_ON_SLEEP", False))
        s.wake_preset = saved.get("wake_preset") or env_preset("ARVEX_DESK_WAKE_PRESET", "m4")
        s.sleep_preset = saved.get("sleep_preset") or env_preset("ARVEX_DESK_SLEEP_PRESET", "m1")
        s.wake_cooldown = env_cooldown("ARVEX_DESK_WAKE_COOLDOWN_MIN")
        s.sleep_cooldown = env_cooldown("ARVEX_DESK_SLEEP_COOLDOWN_MIN")
        self.mover = DeskAuto(s, self._desk, self._push, self._show_moves_desk)
        return True

    def _desk(self) -> Any:
        """The desk skill, only when it has a bridge: no bridge means no move and no complaint on wake."""
        skills = getattr(self._ctx.assistant, "skills", None) or ()
        desk = next((k for k in skills if getattr(k, "name", "") == "desk"), None)
        return desk if desk is not None and getattr(desk, "bridge", None) is not None else None

    def _show_moves_desk(self) -> bool:
        """True when the room show (#1719) itself moves the desk on wake and sleep, so this sends nothing."""
        show = room_show_of(getattr(self._ctx.assistant, "skills", None))
        return show is not None and show.settings.scenes and show.settings.desk and not isinstance(show.desk, NoDesk)

    async def _push(self, text: str) -> None:
        notifier = self._ctx.notifier
        if notifier is not None:
            await notifier.notify(text)

    def tier_for(self, request: object) -> Tier:
        """Turning a move on is the owner's call (a known voice, like the show's desk switch); the rest is harmless."""
        return Tier.CONFIRM if isinstance(request, tuple) and request[0] == "switch" and request[2] else Tier.SAFE

    def match(self, text: str) -> tuple | None:
        t = strip_fillers(text.replace("-", " "), ("can you", "could you", "now"))
        if not t or len(t.split()) > MAX_WORDS:
            return None
        if m := STATUS.fullmatch(t):
            return ("status", which_of(m))
        if m := PRESET.fullmatch(t):
            return ("preset", which_of(m), f"m{NUMBERS[m['n']]}")
        m = ON_FIRST.fullmatch(t) or ON_LAST.fullmatch(t)
        if m is None:
            return None
        which = "wake" if m["it"] else which_of(m)
        if m["it"]:  # "turn it off" only means what was just talked about
            if self._last is None or self._clock() - self._last[1] > _IT_WINDOW:
                return None
            which = self._last[0]
        return ("switch", which, m["on"] == "on")

    async def run(self, ctx: SkillContext, request: tuple) -> str:
        kind, which = request[0], request[1]
        self._last = (which, self._clock())
        label = _NAMES[which]
        if kind == "status":
            return f"{label} is {'on' if self.settings.on(which) else 'off'}, preset {self.settings.preset(which)[1]}."
        if kind == "preset":
            return await self._set(which, "preset", request[2], f"{label} will use preset {request[2][1]}.")
        on = request[2]
        if on and self._desk() is None:
            return NOT_SET
        if on and not self.settings.on(which):
            refused = await self._ask(ctx, which)
            if refused is not None:
                return refused
        return await self._set(which, "on", on, f"{label} is {'on' if on else 'off'}.")

    async def _ask(self, ctx: SkillContext, which: Which) -> str | None:
        """The spoken yes before a move is switched on. None: yes. Otherwise the line to say instead."""
        brain = getattr(ctx.assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:
            return NO_GATE
        if await policy.authorize(self._tool, {"which": which}, brain.confirm, speaker=ctx.speaker):
            return None
        return NOT_ASKED if policy.is_enabled(self._tool.name) else "Desk moves by themselves are switched off."

    async def _set(self, which: Which, field: str, value: bool | str, line: str) -> str:
        key = which if field == "on" else f"{which}_preset"
        if getattr(self.settings, key) == value:
            return line
        data = {"v": 1, "wake": self.settings.wake, "sleep": self.settings.sleep,
                "wake_preset": self.settings.wake_preset, "sleep_preset": self.settings.sleep_preset, key: value}
        try:
            await asyncio.to_thread(save_atomic, self.settings_file, json.dumps(data))
        except OSError as exc:
            log.warning("Couldn't save the desk-on-wake settings (%s)", type(exc).__name__)
            return SAVE_FAILED
        setattr(self.settings, key, value)
        return line

    async def stop_now(self, text: str | None) -> str | None:
        """A stop or the kill switch drops a wake move that hasn't been sent; the desk skill does the stopping."""
        if self.mover is not None and (text is None or desk_stop_words(text) is not None):
            self.mover.cancel()  # every turn comes through here: only the kill switch and stop words count
        return None

    async def close(self) -> None:
        if self.mover is not None:
            await self.mover.close()
