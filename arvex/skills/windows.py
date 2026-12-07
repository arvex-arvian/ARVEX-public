"""Switch, minimise and arrange windows by voice (#69): "switch to VS Code", "minimise everything", "bring them
back", "put Chrome on the left", "maximise Chrome", "minimise this". Between monitors (#238): "move Chrome to
screen 2", "put this on the next screen", "which screen is Spotify on?". Screens are numbered like Windows
Settings (ARVEX_SCREEN_NUMBERS), and a moved window keeps its size and spot (shrunk if the screen is smaller).
A screen can also be named by its nickname (ARVEX_MONITOR_NAMES) or its place (#1212): "move this to the laptop",
"put Spotify on the left screen".
"Throw this left" (#1210) moves the front window to the screen in that direction; `WindowsSkill.throw` is also
what the flick gesture calls.

App names come from the apps skill's list (`AppCatalog.find`), never from window titles, and titles are never
logged, spoken or given to Claude. Nothing is closed, opened without a yes, or typed. ARVEX's own face and side
screens are always left alone. Every action is SAFE and goes through the same gate as the `arrange_windows`
tool, so a switched-off tool stays off on both paths. Off Windows the skill says it can't.
Split (#1746): lines and patterns in _windows_text, Desk in _windows_desk, the tool, do() and the gate in
_windows_tool, match() in _windows_match. Every old name is still importable from here.
"""

from __future__ import annotations

import asyncio
import logging
import re  # noqa: F401
import time  # noqa: F401
from collections.abc import Awaitable, Callable  # noqa: F401

from ..apps import App  # noqa: F401
from ..focus import front_is  # noqa: F401
from ..memory import is_yes  # noqa: F401
from ..monitors import (  # noqa: F401
    DIRECTIONS,
    NO_SCREENS,
    SCREENS_SEEN,
    Monitor,
    list_monitors,
    missing_screen,
    nicknames,
    parse_names,
    plain_name,
    renumber,
    screen_by_name,
    screen_by_number,
    screen_label,
    screen_toward,
    which_screens,
)
from ..screens import parse_order
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from ..tools.policy import Verdict  # noqa: F401
from ..winman import Rect, Window, WindowManager, half, make_window_manager, moved_rect, screen_of, target_front  # noqa: F401
from . import Skill, SkillContext
from . import apps as apps_skill
from ._windows_desk import Desk
from ._windows_match import _WindowsMatch
from ._windows_text import (  # noqa: F401
    _BACK,
    _CLEAR,
    _FILLER,
    _FOCUS,
    _FOCUS_OPEN,
    _NOT_MOVED,
    _NUMBERS,
    _ONE,
    _PLACE_WORDS,
    _SCREEN_ARG,
    _SNAP,
    _THIS,
    _THIS_WORDS,
    _THROW,
    _TO_NICKNAME,
    _TO_SCREEN,
    _WHERE,
    _WHICH,
    ACTIONS,
    ASK_WINDOW,
    DIDNT_WORK,
    NO_GATE,
    NO_SCREEN_THAT_WAY,
    NOTHING_BACK,
    NOTHING_IN_FRONT,
    NOTHING_TO_CLEAR,
    ONE_SCREEN,
    PAUSED,
    SWITCHED_OFF,
    _area,
    _direction_word,
    _moved_nothing,
    _no_names,
    _on,
    _plain,
    _rect_of,
    _screen,
    _screen_arg,
    pick_window,
)
from ._windows_tool import ArrangeWindowsTool, _WindowsActions
from .pc import CANT

log = logging.getLogger(__name__)


class WindowsSkill(_WindowsMatch, _WindowsActions, Skill):
    name = "windows"

    def __init__(self, wm: WindowManager | None = None, apps=None,
                 screens: Callable[[], list[Monitor]] | None = None) -> None:
        self.wm = wm
        self._apps = apps
        self._screens = screens
        self._nicknames: set[str] = set()  # ARVEX_MONITOR_NAMES in plain_name form, for match(); never reads monitors
        self.desk: Desk | None = None
        self._ctx: SkillContext | None = None
        self._pending: tuple[str, object, float] | None = None  # ("open", App) or (action, [App, App])

    def setup(self, ctx: SkillContext) -> bool:
        screens = self._screens
        if screens is None:
            order = parse_order(str(getattr(ctx.settings, "screen_numbers", "") or ""))
            screens = lambda: renumber(list_monitors(), order)  # noqa: E731 - read fresh: screens come and go
        spoken = str(getattr(ctx.settings, "monitor_names", "") or "")
        self._nicknames = nicknames(spoken)
        self._ctx = ctx
        self.desk = Desk(self.wm or make_window_manager(), self._apps, screens,
                         lambda monitors: parse_names(spoken, monitors), self._tell_face)
        return True  # off Windows it stays on to say it can't

    async def _tell_face(self, old: Monitor, new: Monitor) -> None:
        """Tell the face a window moved from `old` to `new`: screen rectangles only, nothing about the window.

        The face draws the trail, or skips it when "window trails" is off. Voice moves, throws and the flick
        all arrive here through `Desk._move`."""
        hub = self._ctx.hub if self._ctx is not None else None
        if hub is not None:
            await hub.broadcast({"type": "window_moved", "old": _rect_of(old), "new": _rect_of(new)})

    def tools(self) -> list[Tool]:
        return [ArrangeWindowsTool(self)] if self.desk is not None and self.desk.wm.available else []

    async def run(self, ctx: SkillContext, request) -> str:
        action, target = request
        if self.desk is None or not self.desk.wm.available:
            return CANT
        if action == "throw":
            return await self.throw(DIRECTIONS[str(target)], ctx) or ""
        refused = await self._gate(ctx, action, target)
        if refused:
            return refused
        if action == "open":
            apps = self.desk.apps
            refused = await apps_skill.AppsSkill._gate(ctx, apps_skill.OpenAppTool(apps), target)
            return refused or await apps.open(target)
        return await self.do(action, target, offer=True)

    async def throw(self, direction: tuple[float, float], ctx: SkillContext | None = None,
                    quiet: bool = False) -> str | None:
        """Move the front window (never ARVEX's own) to the screen in `direction`, screen coordinates (y down).

        The voice command and the flick gesture (#1209) both come here, through the same gate as `arrange_windows`.
        `quiet` is the gesture path: it is logged as a gesture, and a flick with no screen that way returns None
        so nothing is spoken mid-gesture. A refusal (paused, switched off) is still returned."""
        desk = self.desk
        if desk is None or not desk.wm.available:
            return CANT
        brain = getattr(getattr(ctx or self._ctx, "assistant", None), "brain", None)
        source = "gesture" if quiet else "voice"
        refused, verdict, args = await self._check(brain, "throw", _direction_word(direction), source)
        if refused or verdict is None:
            return refused or NO_GATE
        try:
            window = target_front(await asyncio.to_thread(desk.wm.windows))
            said = NOTHING_IN_FRONT if window is None else await desk.throw(window, direction)
            ok, result = said not in _NOT_MOVED, said
        except Exception as exc:  # the flick calls this outside a voice turn: nothing may escape into the gesture
            log.warning("Throwing a window failed (%s)", type(exc).__name__)
            said, ok, result = CANT, False, f"failed ({type(exc).__name__})"
        await brain.policy.finish(ArrangeWindowsTool(self), args, verdict, ok, result, source)  # allowed moves too
        return None if quiet and said in (NO_SCREEN_THAT_WAY, ONE_SCREEN) else said
