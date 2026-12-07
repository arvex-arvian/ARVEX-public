"""The browser skill's spoken commands: the patterns, the screen lines and match() (#1745: moved from browser.py)."""

from __future__ import annotations

import re
from typing import Any

from ..browser.pool import number_word, say_list
from ..commands import jobs_command
from .browser_sitelist import find_site
from .web import _plain

_YOUR = r"in\s+your\s+(?:own\s+)?(?:browser|chrome)"
_OPEN = re.compile(r"(?:open|go to|load|show me|show)\s+(.+?)\s+" + _YOUR)
_USE = re.compile(r"use\s+your\s+(?:own\s+)?(?:browser|chrome)\s+to\s+open\s+(.+)")
_STOP = frozenset({"stop the browser", "stop your browser", "stop browsing", "stop filling", "stop filling the form",
                   "stop filling in the form", "stop the form"})
_STOP_ALL = frozenset({"stop", "stop all", "stop them all", "stop both", "stop all of them"})
_STOP_ONE = re.compile(r"(?:stop|cancel)\s+(?:filling\s+)?(?:the\s+)?(.+?)(\s+(?:one|window))?")
_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine".split(), start=1)}
_N = r"(?:[1-9]|" + "|".join(_NUMBERS) + ")"
_NS = rf"({_N}(?:\s+(?:and\s+)?{_N}){{0,2}})"
_SCREEN = r"(?:screens?|displays?|monitors?)"
_BROWSER = r"your\s+(?:own\s+)?(?:browser|chrome)(?:\s+windows?)?"
_SCREENS = re.compile(rf"use\s+{_SCREEN}\s+{_NS}\s+for\s+{_BROWSER}"
                      rf"|(?:put|use|open)\s+{_BROWSER}\s+on\s+{_SCREEN}\s+{_NS}")

SCREENS_SAVED = "Right. My browser windows will open on {screens}."
SCREENS_SAVED_OPEN = " The open ones stay where they are."
SCREENS_FACE_DROPPED = "Screen {face} has my face on it, so I'll use {screens} only."
SCREENS_FACE_ONLY = "That's my face's screen, so I've left the setting as it was."
SCREENS_MISSING = "I can only find {n} screens, so I've left the setting as it was."
SCREENS_UNKNOWN = "I can't see your screens from here, so I've left the setting as it was."


def _screens_phrase(numbers: list[int]) -> str:
    return ("screen " if len(numbers) == 1 else "screens ") + say_list([number_word(n) for n in numbers])


class BrowserMatchMixin:
    """BrowserSkill.match, moved here verbatim (#1745)."""

    def match(self, text: str) -> tuple[str, Any] | None:
        t = _plain(text)
        if not t or len(t.split()) > 10:
            return None
        found = _SCREENS.fullmatch(t)
        if found:
            words = next(g for g in found.groups() if g)
            return ("screens", [_NUMBERS.get(w, int(w) if w.isdigit() else 0) for w in re.findall(rf"{_N}", words)])
        if t in _STOP:
            return ("stop", "")
        pool = self.pool
        if pool is not None and pool.live():  # these belong to the browser only while a window is open
            if jobs_command(text) == ("status", ""):
                return ("status", "")
            if t in _STOP_ALL and pool.busy():
                return ("stop", "")
            one = _STOP_ONE.fullmatch(t)
            if one and self.browser is not None:
                site = find_site(one.group(1), self.browser.sites)
                if site is not None and (pool.get(site.key) is not None or one.group(2)):
                    return ("stop_one", site.key)
        found = _OPEN.fullmatch(t) or _USE.fullmatch(t)
        if found:
            return ("open", found.group(1))
        return None
