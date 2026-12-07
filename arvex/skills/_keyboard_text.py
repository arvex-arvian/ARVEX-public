"""The keyboard skill's spoken lines, limits and key words. Split from keyboard.py (#1748)."""

from __future__ import annotations

import re

MAX_CHARS = 200
CANT = "I can't do that here."
NO_PASSWORD = "I won't type into a password field."
TOO_LONG = f"That's too long to type. The limit is {MAX_CHARS} characters."
NOTHING = "There's nothing to type."
BAD_KEYS = "I can't press that. I only press Ctrl, Shift or Alt with a letter, number or F key, and a few single keys."
NOT_SAID = "You need to say it yourself. I only type or press what you ask in your own words."
MODIFIER_HELD = "A modifier key is still held down, so I won't press anything."
MOVED = "The window changed, so I stopped."
BLOCKED = "That window won't take my typing."
NO_YES = "I need your yes first."
DONE = "Done."
MODIFIER_WAIT = 0.5  # seconds to wait for a held Ctrl, Alt or Win (the push-to-talk hotkey) to come up
POLL = 0.05

MODS = ("ctrl", "shift", "alt")
NAMED = frozenset({"enter", "tab", "esc", "backspace", "delete", "up", "down", "left", "right", "home", "end",
                   "pageup", "pagedown"})
_WORDS = {"control": "ctrl", "escape": "esc", "return": "enter", "del": "delete", "pgup": "pageup",
          "pgdn": "pagedown", "pagedown": "pagedown", "pageup": "pageup", "arrow": ""}
_NUMBERS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve"
                                            .split())}
_PRESS = re.compile(r"\b(?:press|hit)\b", re.I)
