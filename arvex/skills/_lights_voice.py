"""What Dilshan says to the lights (#1702): a scene's own phrases ("party mode", "dance"), "<name> scene",
"lights to <name>", "lights off" (and "stop the lights"), "what scenes do you have", and "find the lights" (#2059).

Whole short commands only, so "what is party mode" or "turn the lights off in an hour" go to Claude.
"""

from __future__ import annotations

import re

from ..scenes import Scene
from . import strip_fillers

FILLER_WORDS = ("can you", "could you", "for me", "now", "the", "my", "all")

_OFF = re.compile(
    r"(?:turn |switch )?(?:desk |room )?lights? off|(?:turn|switch) off (?:desk |room )?lights?|lights out"
    r"|(?:stop|end) (?:lights?|scene|party mode|party|dancing)|party mode off")
_LIST = re.compile(r"(?:what|which) (?:light )?scenes (?:do you have|have you got|are there|can you play)"
                   r"|list (?:light )?scenes")
_FIND = re.compile(r"(?:find|check) lights?|where (?:are|s|is) lights?|lights? status|status of lights?"
                   r"|are lights working")  # #2059; "where's" loses its apostrophe to `strip_fillers`
_BY_NAME = re.compile(r"(?:play |start |run )?([a-z0-9_-]+) scene|lights? to ([a-z0-9_-]+)(?: scene)?")


def scene_phrases(scenes: dict[str, Scene]) -> dict[str, str]:
    """Each scene phrase, the way `lights_command` will compare it, to its scene's name."""
    out: dict[str, str] = {}
    for scene in scenes.values():
        for phrase in scene.phrases:
            out.setdefault(strip_fillers(phrase, FILLER_WORDS), scene.name)
    out.pop("", None)
    return out


def lights_command(text: str, phrases: dict[str, str], names: set[str]) -> tuple[str, str] | None:
    """("off", ""), ("list", ""), ("find", ""), ("scene", name), or None when `text` isn't for the lights."""
    t = strip_fillers(text, FILLER_WORDS)
    if not t:
        return None
    if _OFF.fullmatch(t):
        return ("off", "")
    if _LIST.fullmatch(t):
        return ("list", "")
    if _FIND.fullmatch(t):
        return ("find", "")
    if t in phrases:
        return ("scene", phrases[t])
    m = _BY_NAME.fullmatch(t)
    name = (m.group(1) or m.group(2)) if m else None
    return ("scene", name) if name in names else None
