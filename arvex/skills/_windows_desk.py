"""The windows skill's Desk, the window actions shared by voice and tool (split out of windows.py, #1746)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from ..apps import App
from ..focus import front_is
from ..monitors import (
    NO_SCREENS,
    Monitor,
    missing_screen,
    screen_by_name,
    screen_by_number,
    screen_toward,
    which_screens,
)
from ..winman import Rect, Window, WindowManager, half, moved_rect, screen_of
from . import apps as apps_skill
from ._windows_text import (
    DIDNT_WORK,
    NO_SCREEN_THAT_WAY,
    NOTHING_BACK,
    NOTHING_IN_FRONT,
    NOTHING_TO_CLEAR,
    ONE_SCREEN,
    _area,
    _no_names,
    _on,
)

log = logging.getLogger(f"{__package__}.windows")  # the same logger as before the split


class Desk:
    """The window actions, shared by the voice command and the tool. Remembers what "clear" minimised."""

    def __init__(self, wm: WindowManager, apps=None, screens: Callable[[], list[Monitor]] = list,
                 names: Callable[[list[Monitor]], dict[int, str]] = _no_names,
                 on_moved: Callable[[Monitor, Monitor], Awaitable[None]] | None = None) -> None:
        self.wm = wm
        self.on_moved = on_moved  # told (old screen, new screen) after a window really moved (#1213)
        self._apps = apps
        self.screens = screens  # the monitors, numbered like Windows Settings
        self.names = names  # their nicknames (ARVEX_MONITOR_NAMES), parsed against the screens read on each move
        self.cleared: list[int] = []

    @property
    def apps(self):
        return self._apps if self._apps is not None else apps_skill.shared

    async def _call(self, fn, *args):
        return await asyncio.to_thread(fn, *args)

    async def clear(self) -> str:
        windows = await self._call(self.wm.windows)
        done: list[int] = []
        for w in windows:
            if w.own or w.minimised:
                continue
            try:
                await self._call(self.wm.minimise, w.handle)
            except OSError:  # an elevated window: Windows won't let a normal app touch it
                continue
            done.append(w.handle)
        if not done:
            return NOTHING_TO_CLEAR
        self.cleared = done
        return "Desktop clear."

    async def bring_back(self) -> str:
        cleared, self.cleared = self.cleared, []
        back = 0
        for handle in reversed(cleared):  # back to front, so the old front window ends on top
            try:
                if await self._call(self.wm.exists_minimised, handle):
                    await self._call(self.wm.restore, handle)
                    back += 1
            except OSError:
                continue
        return "Windows back." if back else NOTHING_BACK

    async def to_screen(self, window: Window, name: str | None, screen: int | str) -> str:
        """Move one window to a screen, keeping its size, spot and maximised state. `screen` is a number, "next",
        or a spoken nickname or place ("laptop", "top middle"); one that fits no screen, or several, moves nothing."""
        screens = await self._call(self.screens)
        if not screens:
            return NO_SCREENS
        names = self.names(screens)
        here = screen_of(window.rect, screens) if not window.minimised else None
        if screen == "next":
            if len(screens) < 2:
                return ONE_SCREEN
            order = sorted(screens, key=lambda m: m.number)
            target = order[(order.index(here) + 1) % len(order)] if here in order else order[0]
        elif isinstance(screen, int):
            target = screen_by_number(screens, screen)
            if target is None:
                return missing_screen(screens)
        else:
            target = screen_by_name(screens, names, screen)
            if target is None:
                return which_screens(screens, names)
        return await self._move(window, here, target, name, names)

    async def throw(self, window: Window, direction: tuple[float, float]) -> str:
        """Move one window to the screen in `direction` (screen coordinates, y down), like to_screen."""
        screens = await self._call(self.screens)
        if not screens:
            return NO_SCREENS
        here = screen_of(window.rect, screens) if not window.minimised else None
        if here is None:
            return NOTHING_IN_FRONT
        if len(screens) < 2:
            return ONE_SCREEN
        target = screen_toward(screens, here, direction)
        if target is None:
            return NO_SCREEN_THAT_WAY
        return await self._move(window, here, target, None, self.names(screens))

    async def _move(self, window: Window, here: Monitor | None, target: Monitor, name: str | None,
                    names: dict[int, str]) -> str:
        on = _on(target, names)
        said = f"{name}'s on {on}." if name else f"It's on {on}."
        if here is target:
            return f"{name} is already on {on}." if name else f"It's already on {on}."
        try:
            area = await self._call(self.wm.work_area_at, target.x + target.width // 2, target.y + target.height // 2)
            if window.minimised or here is None:  # no real spot to keep: the middle of the target
                source = window.rect if window.rect.width > 0 else Rect(0, 0, area.width // 2, area.height // 2)
                rect = moved_rect(source, source, area)
            else:
                rect = moved_rect(window.rect, window.work_area if window.work_area.width else _area(here), area)
            await self._call(self.wm.place, window.handle, rect)
            if window.maximised:
                await self._call(self.wm.maximise, window.handle)
        except OSError:
            return DIDNT_WORK
        if self.on_moved is not None and here is not None:  # no old screen for a minimised window: no trail
            try:
                await self.on_moved(here, target)
            except Exception as exc:  # the trail is decoration: the move already worked
                log.warning("Telling the face about a moved window failed (%s)", type(exc).__name__)
        return said

    async def where(self, windows: list[Window], app: App) -> str:
        """"Chrome is on screen 2." Only the app's own windows, never their titles."""
        mine = [w for w in windows if not w.own and front_is(app, w.exe)]
        if not mine:
            return f"{app.name} isn't open."
        shown = [w for w in mine if not w.minimised]
        if not shown:
            return f"{app.name} is minimised."
        screens = await self._call(self.screens)
        if not screens:
            return f"{app.name} is open, but {NO_SCREENS[0].lower()}{NO_SCREENS[1:]}"
        on_screens = sorted({m for w in shown if (m := screen_of(w.rect, screens)) is not None},
                            key=lambda m: m.number)
        if not on_screens:
            return f"{app.name} is open, but off every screen."
        names = self.names(screens)
        numbers = [m.number for m in on_screens]
        if not any(n in names for n in numbers):  # no nicknames: "screens 1 and 2"
            if len(numbers) == 1:
                line = f"{app.name} is on screen {numbers[0]}"
            else:
                line = f"{app.name} has windows on screens {', '.join(map(str, numbers[:-1]))} and {numbers[-1]}"
        else:
            places = [_on(m, names) for m in on_screens]
            if len(places) == 1:
                line = f"{app.name} is on {places[0]}"
            else:
                line = f"{app.name} has windows on {', '.join(places[:-1])} and {places[-1]}"
        hidden = len(mine) - len(shown)
        return line + (f", and {hidden} minimised." if hidden else ".")

    async def act(self, action: str, window: Window, name: str | None) -> str:
        """One window: focus, minimise, maximise, restore, left or right. `name` is the app's name, if said."""
        try:
            if action == "focus":
                if await self._call(self.wm.focus, window.handle):
                    return f"{name} is up."
                return f"{name} is restored, but Windows kept the focus here."
            if action == "minimise":
                await self._call(self.wm.minimise, window.handle)
                return f"{name} is minimised." if name else "Minimised."
            if action == "maximise":
                await self._call(self.wm.maximise, window.handle)
                return f"{name}'s maximised." if name else "Maximised."
            if action == "restore":
                await self._call(self.wm.restore, window.handle)
                return f"{name} is restored." if name else "Restored."
            await self._call(self.wm.place, window.handle, half(window.work_area, action))  # type: ignore[arg-type]
            return f"{name}'s on the {action}." if name else f"It's on the {action}."
        except OSError:
            return DIDNT_WORK
