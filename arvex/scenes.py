"""Named light scenes (#1702): "party mode", "wake scene", "sleep scene", read from `config/scenes/*.json`.

Each scene is one small JSON file, so a new scene needs no code: copy a file, change the words (`docs/scenes.md`).
This module only reads and checks the files. It never touches the network: the lights skill
(`arvex/skills/lights.py`) plays them. It sits outside `skills/` because the wake and sleep routines (#1719, #1666)
reuse it. A broken file is logged and skipped, never an error at start.

A scene: `name`, `phrases` (what Dilshan says), `steps` (each `{"zones": {zone: state}, "hold": seconds}`),
`loop` (play the steps again until stopped or `max_seconds`), `max_seconds`, and an optional `desk` that is kept
for the desk control (#1664) and not played yet. The zone `all` means every zone in the zones file.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[1]
SCENES_DIR = ROOT_DIR / "config" / "scenes"

ALL_ZONES = "all"
MAX_SCENES = 50  # files read from the folder
MAX_STEPS = 200
MAX_ZONES = 16  # zones in one step
MIN_HOLD, MAX_HOLD = 0.2, 600.0
DEFAULT_SECONDS, CAP_SECONDS = 300.0, 1800.0  # a looping scene never runs past 30 minutes
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
_ZONE = re.compile(r"[a-z0-9_]{1,24}")
_BYTE_KEYS = ("bri", "fx", "sx", "ix", "pal")  # WLED's brightness, effect, speed, intensity, palette: 0-255


def normalise(text: str) -> str:
    """Lowercase words only, so "Party mode!" and "party  mode" are the same phrase."""
    return " ".join(re.sub(r"[^\w\s]", " ", str(text).lower()).split())


@dataclass(frozen=True)
class Step:
    zones: dict[str, dict]  # zone name (or "all") -> a checked WLED state
    hold: float


@dataclass(frozen=True)
class Scene:
    name: str
    phrases: tuple[str, ...]
    steps: tuple[Step, ...]
    loop: bool = False
    max_seconds: float = DEFAULT_SECONDS
    desk: object = None  # for the desk control (#1664); logged and ignored here


def _byte(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 255


def check_state(data: object, where: str) -> dict:
    """One zone's state, with only the WLED keys ARVEX knows. Raises ValueError saying what is wrong."""
    if not isinstance(data, dict) or not data:
        raise ValueError(f"{where}: a state must be an object such as {{\"on\": true, \"bri\": 128}}")
    state: dict = {}
    for key, value in data.items():
        if key == "on":
            if not isinstance(value, bool):
                raise ValueError(f"{where}: on must be true or false")
        elif key in _BYTE_KEYS:
            if not _byte(value):
                raise ValueError(f"{where}: {key} must be a whole number from 0 to 255")
        elif key == "col":
            if (not isinstance(value, list) or not 1 <= len(value) <= 3
                    or not all(isinstance(c, list) and len(c) == 3 and all(map(_byte, c)) for c in value)):
                raise ValueError(f"{where}: col must be up to three [red, green, blue] colours, 0-255 each")
            value = [list(c) for c in value]
        else:
            raise ValueError(f"{where}: unknown key {key!r}")
        state[key] = value
    return state


def _steps(raw: object) -> tuple[Step, ...]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STEPS:
        raise ValueError(f"steps must be a list of 1 to {MAX_STEPS} steps")
    steps = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"step {i} must be an object")
        zones = item.get("zones")
        if not isinstance(zones, dict) or not 1 <= len(zones) <= MAX_ZONES:
            raise ValueError(f"step {i}: zones must name 1 to {MAX_ZONES} zones")
        for zone in zones:
            if not isinstance(zone, str) or not _ZONE.fullmatch(zone):
                raise ValueError(f"step {i}: zone names are 1-24 lowercase letters, digits or _")
        hold = item.get("hold", 1.0)
        if isinstance(hold, bool) or not isinstance(hold, (int, float)) or not MIN_HOLD <= hold <= MAX_HOLD:
            raise ValueError(f"step {i}: hold must be {MIN_HOLD} to {MAX_HOLD:.0f} seconds")
        steps.append(Step({z: check_state(s, f"step {i} zone {z}") for z, s in zones.items()}, float(hold)))
    return tuple(steps)


def parse_scene(data: object, fallback_name: str = "") -> Scene:
    """Checks one scene's content; raises ValueError saying what is wrong."""
    if not isinstance(data, dict):
        raise ValueError("a scene must be a JSON object")
    name = data.get("name", fallback_name)
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("name must be 1-32 lowercase letters, digits, - or _")
    raw_phrases = data.get("phrases", [])
    if not isinstance(raw_phrases, list) or not all(isinstance(p, str) for p in raw_phrases):
        raise ValueError("phrases must be a list of words to say")
    phrases = tuple(dict.fromkeys(p for p in (normalise(p) for p in raw_phrases) if p))
    loop = data.get("loop", False)
    if not isinstance(loop, bool):
        raise ValueError("loop must be true or false")
    seconds = data.get("max_seconds", DEFAULT_SECONDS)
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds <= 0:
        raise ValueError("max_seconds must be a number above 0")
    return Scene(name, phrases, _steps(data.get("steps")), loop, min(float(seconds), CAP_SECONDS), data.get("desk"))


def load_scenes(directory: Path | None = None) -> dict[str, Scene]:
    """Every valid `*.json` scene in the folder, by name. Bad files and repeated names are logged and skipped."""
    folder = directory or SCENES_DIR
    scenes: dict[str, Scene] = {}
    try:
        files = sorted(folder.glob("*.json"))[:MAX_SCENES]
    except OSError:
        return scenes
    for path in files:
        try:
            scene = parse_scene(json.loads(path.read_text(encoding="utf-8")), path.stem)
        except (OSError, ValueError) as exc:  # json.JSONDecodeError is a ValueError
            log.warning("Scene file %s skipped: %s", path.name, exc)
            continue
        if scene.name in scenes:
            log.warning("Scene file %s skipped: the name %s is already used", path.name, scene.name)
            continue
        scenes[scene.name] = scene
    return scenes
