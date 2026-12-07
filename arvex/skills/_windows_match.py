"""The windows skill's phrase matching (split out of windows.py, #1746)."""

from __future__ import annotations

import time

from ..memory import is_yes
from ..monitors import plain_name
from . import apps as apps_skill
from ._windows_text import (
    _BACK,
    _CLEAR,
    _FOCUS,
    _FOCUS_OPEN,
    _ONE,
    _PLACE_WORDS,
    _SNAP,
    _THIS,
    _THROW,
    _TO_NICKNAME,
    _TO_SCREEN,
    _WHERE,
    _WHICH,
    _plain,
    _screen,
    pick_window,
)


class _WindowsMatch:
    """WindowsSkill's match() and its helpers (a mixin, so WindowsSkill itself stays in windows.py)."""

    def match(self, text: str):
        t = _plain(text)
        pending, self._pending = self._pending, None  # anything else clears the question
        if pending and time.monotonic() < pending[2]:
            if pending[0] == "open" and (is_yes(text) or t in ("open it", "yes open it")):
                return ("open", pending[1])
            if pending[0] != "open":
                pick = apps_skill.AppsSkill._pick(t, pending[1])  # type: ignore[arg-type]
                if pick is not None:
                    return (pending[0], pick)
        if found := _THROW.fullmatch(t):
            return ("throw", next(g for g in found.groups() if g))
        if _CLEAR.fullmatch(t):
            return ("clear_desktop", None)
        if _BACK.fullmatch(t):
            return ("restore_desktop", None)
        if found := _TO_SCREEN.fullmatch(t):
            screen = self._claim(found.group(2) or found.group(3))
            return None if screen is None else self._named(f"screen:{screen}", found.group(1) or "")
        if (found := _TO_NICKNAME.fullmatch(t)) and plain_name(found.group(2)) not in ("left", "right"):
            if plain_name(found.group(2)) in self._nicknames:  # "left"/"right" stay the half snap below
                return self._named(f"screen:{plain_name(found.group(2))}", found.group(1) or "")
        if found := _WHICH.fullmatch(t):
            return self._named("where", found.group(1), need_name=True)
        if (found := _WHERE.fullmatch(t)) and self._has_window(found.group(1)):
            return self._named("where", found.group(1), need_name=True)
        if found := _SNAP.fullmatch(t):
            if found.group(3):
                return (found.group(3), None)
            return self._named(found.group(2), found.group(1))
        if found := _FOCUS.fullmatch(t):
            return self._named("focus", found.group(1), need_name=True)
        if (found := _FOCUS_OPEN.fullmatch(t)) and self._has_window(found.group(1)):
            return self._named("focus", found.group(1), need_name=True)
        if found := _ONE.fullmatch(t):
            verb = found.group(1)
            action = "minimise" if verb.startswith(("minimi", "hide")) else \
                "maximise" if verb.startswith("maximi") else "restore"
            return self._named(action, found.group(2))
        return None

    def _claim(self, slot: str) -> int | str | None:
        """The screen a spoken slot names (a number, "next", a configured nickname or a place), else None, so
        "put it on the big screen" is left to Claude. Whether the screen exists now is decided when it moves."""
        if (screen := _screen(slot)) is not None:
            return screen
        word = plain_name(slot)
        if word in self._nicknames or (word.split() and len(word.split()) <= 2 and set(word.split()) <= _PLACE_WORDS):
            return word
        return None

    def _has_window(self, target: str) -> bool:
        """Whether an app with this name is on the list and has a window open now (a quick look, no titles)."""
        desk = self.desk
        apps = desk.apps if desk else None
        if desk is None or apps is None or not desk.wm.available or len(target.split()) > 4:
            return False
        found = apps.catalog.find(target.strip())
        if found.kind == "none":
            return False
        try:
            windows = desk.wm.windows()
        except OSError:
            return False
        return any(pick_window(windows, app) is not None for app in found.apps)

    def _named(self, action: str, target: str, need_name: bool = False):
        target = target.strip()
        if target in _THIS:
            return None if need_name else (action, None)
        apps = self.desk.apps if self.desk else None
        if len(target.split()) > 4 or apps is None or apps.catalog.find(target).kind == "none":
            return None  # not an app on the list: Claude has the tool and everything else
        return (action, target)
