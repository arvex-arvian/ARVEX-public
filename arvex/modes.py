"""Offline multi-device modes (#1944): "game mode" and its "off", read from `config/modes/<name>.json`.

One file holds a mode's phrases, the screens it leaves alone and the desk preset it moves to, so the words, the
steps and the screens live in one place in the repo. This module only reads and checks the file; it never touches
the network, the screens or the desk (`arvex/skills/game_mode.py` plays it). A missing or broken file is logged and
the mode stays off, never an error at start.

A mode: `name`, `on` and `off` (whole phrases, compared after `scenes.normalise`), `keep_screens` (screen ids from
`config/room-show/screens.json` that never go black), `desk_on` and `desk_off` (`m1`..`m4` or null: only a preset
tap, never `save`, `up` or `down`), the lines ARVEX says (`say_on`, `say_off`, `say_already_off`), and `both_pcs`
(optional, false by default: whether the other laptop plays it too; false is the rollback switch).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from .scenes import ROOT_DIR, normalise

log = logging.getLogger(__name__)

MODES_DIR = ROOT_DIR / "config" / "modes"
MAX_BYTES = 20_000
MAX_PHRASES = 20
PRESETS = ("m1", "m2", "m3", "m4")  # the only desk buttons a mode may name
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
_SCREEN = re.compile(r"[A-Za-z0-9_-]{1,16}")
_LINES = ("say_on", "say_off", "say_already_off")


@dataclass(frozen=True)
class Mode:
    name: str
    on: tuple[str, ...]
    off: tuple[str, ...]
    keep_screens: frozenset[str]
    desk_on: str | None
    desk_off: str | None
    say_on: str
    say_off: str
    say_already_off: str
    both_pcs: bool = False  # true: the other laptop plays it too, over the signed link (#1944 part 2)

    def match(self, text: str) -> str | None:
        """"on" or "off" when `text` is one of the phrases, whole; else None."""
        t = normalise(text)
        if t in self.off:
            return "off"
        return "on" if t in self.on else None


def _phrases(data: dict, key: str) -> tuple[str, ...]:
    raw = data.get(key)
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PHRASES or not all(isinstance(p, str) for p in raw):
        raise ValueError(f"{key} must be a list of 1 to {MAX_PHRASES} phrases")
    phrases = tuple(dict.fromkeys(p for p in (normalise(p) for p in raw) if p))
    if not phrases:
        raise ValueError(f"{key} has no words")
    return phrases


def _preset(data: dict, key: str) -> str | None:
    value = data.get(key)
    if value is not None and value not in PRESETS:
        raise ValueError(f"{key} must be one of {', '.join(PRESETS)} or null")
    return value


def parse_mode(data: object) -> Mode:
    """Checks one mode's content; raises ValueError saying what is wrong."""
    if not isinstance(data, dict):
        raise ValueError("a mode must be a JSON object")
    name = data.get("name")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("name must be 1-32 lowercase letters, digits, - or _")
    on, off = _phrases(data, "on"), _phrases(data, "off")
    if set(on) & set(off):
        raise ValueError("a phrase can't be in both on and off")
    keep = data.get("keep_screens", [])
    if not isinstance(keep, list) or not all(isinstance(s, str) and _SCREEN.fullmatch(s) for s in keep):
        raise ValueError("keep_screens must be a list of screen ids such as \"BOT\"")
    lines = {k: data.get(k) for k in _LINES}
    if not all(isinstance(v, str) and 0 < len(v) <= 120 for v in lines.values()):
        raise ValueError("say_on, say_off and say_already_off must each be a short line")
    both = data.get("both_pcs", False)
    if not isinstance(both, bool):
        raise ValueError("both_pcs must be true or false")
    return Mode(name, on, off, frozenset(keep), _preset(data, "desk_on"), _preset(data, "desk_off"), **lines,
                both_pcs=both)


def load_mode(path: Path) -> Mode | None:
    """The mode in `path`, or None (with one log line saying why) when it is missing, too big or broken."""
    try:
        if path.stat().st_size > MAX_BYTES:
            log.warning("Mode file %s is too big, so that mode is off", path.name)
            return None
        return parse_mode(json.loads(path.read_text(encoding="utf-8")))
    except OSError:
        log.info("No mode file %s, so that mode is off", path.name)
    except ValueError as exc:  # json.JSONDecodeError is a ValueError
        log.warning("Mode file %s skipped: %s", path.name, exc)
    return None
