"""Type text and press one key combination in the window that has focus (#73).

Both tools are CONFIRM tier, so nothing happens without a spoken yes. They refuse to type into a
password box (and when that can't be checked), only press combos from a short allow-list, and the
words typed come from what Dilshan said, never from a web page or an email. Neither the typed text
nor the keys ever go to a log or into a tool result.

Everything that touches Windows sits behind `KeyboardAdapter`, so tests use a fake. Off Windows, or
without comtypes, `make_adapter()` gives an adapter that raises `KeyboardUnavailable`.
Known gap: custom-drawn controls, games and some remote desktop windows don't report IsPassword.

Split into small modules (#1748): the lines, limits and key words in `_keyboard_text`, the errors,
`Combo`, `Focus` and the adapter protocol in `_keyboard_types`, the Windows adapter and `make_adapter`
in `_keyboard_windows`, `clean_text` and `parse_combo` in `_keyboard_words`, the two tools in
`_keyboard_tools`, and the skill's `setup`, `tools`, `match` and `run` in `_keyboard_skill`.
To swap `make_adapter` in a test, patch `arvex.skills._keyboard_skill.make_adapter`: patching it
here changes nothing.
"""

from __future__ import annotations

import asyncio  # noqa: F401
import contextlib  # noqa: F401
import logging
import re  # noqa: F401
import sys  # noqa: F401
import unicodedata  # noqa: F401
from dataclasses import dataclass  # noqa: F401
from typing import Protocol  # noqa: F401

from .. import focus as focus_rules  # noqa: F401
from ..focus import RecentOpen  # noqa: F401
from ..text import squash  # noqa: F401
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext  # noqa: F401
from ._keyboard_skill import _KeyboardMixin
from ._keyboard_text import (  # noqa: F401
    _NUMBERS,
    _PRESS,
    _WORDS,
    BAD_KEYS,
    BLOCKED,
    CANT,
    DONE,
    MAX_CHARS,
    MODIFIER_HELD,
    MODIFIER_WAIT,
    MODS,
    MOVED,
    NAMED,
    NO_PASSWORD,
    NO_YES,
    NOT_SAID,
    NOTHING,
    POLL,
    TOO_LONG,
)
from ._keyboard_tools import PressKeysTool, TypeTextTool, _KeyTool  # noqa: F401
from ._keyboard_types import (  # noqa: F401
    Combo,
    Focus,
    FocusChanged,
    FocusUnknown,
    InputBlocked,
    KeyboardAdapter,
    KeyboardUnavailable,
    UnavailableAdapter,
)
from ._keyboard_windows import WindowsKeyboardAdapter, make_adapter  # noqa: F401
from ._keyboard_words import _PRESS_CMD, _TYPE, clean_text, parse_combo  # noqa: F401

log = logging.getLogger(__name__)


class KeyboardSkill(_KeyboardMixin, Skill):
    name = "keyboard"
    needs_speaker = True  # the voice lock verdict goes to the gate with each spoken command

    def __init__(self, adapter: KeyboardAdapter | None = None, wait: float = MODIFIER_WAIT) -> None:
        self.adapter = adapter
        self.wait = wait
