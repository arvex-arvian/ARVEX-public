"""The wall touchscreen's saved calibration (#1946): calibrate once, and "turn wall touch on" works after a restart.

`data/wall_touch.json` holds only `v`, the four corners where the fingertip was in the camera picture (0..1, in
CORNERS order) and the screen rect `[left, top, right, bottom]` they map to. No frames and no hand points. Written
atomically (tmp + os.replace, like language.py). A missing, unreadable, wrong-version or bad file counts as "not set
up": it never crashes and nothing about the points is logged. Deleting the file forgets the calibration.
"""

from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .airgestures import Point
from .config import PROJECT_ROOT
from .wall_touch import CalibrationError, check_corners

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "wall_touch.json"  # data/ is git-ignored; tests point it elsewhere (conftest)
VERSION = 1

Screen = tuple[int, int, int, int]  # left, top, right, bottom in screen pixels


@dataclass(frozen=True)
class Saved:
    corners: tuple[Point, Point, Point, Point]
    screen: Screen


def screen_of(rect: Any) -> Screen:
    """`(left, top, right, bottom)` of a monitor Rect, or of Air Control's desktop box (left, top, width, height)."""
    left, top = int(rect.left), int(rect.top)
    return left, top, left + int(rect.width), top + int(rect.height)


def save(path: Path, corners: list[Point], screen: Screen) -> bool:
    data = {"v": VERSION, "corners": [[float(x), float(y)] for x, y in corners], "screen": [int(n) for n in screen]}
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("Couldn't save the wall calibration (%s); it lasts until ARVEX restarts.", type(exc).__name__)
        return False
    return True


def load(path: Path) -> Saved | None:
    """The saved calibration, or None when there is none or it can't be used."""
    if not path.is_file():
        return None
    try:
        saved = _parse(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, CalibrationError):  # ValueError covers bad JSON
        saved = None
    if saved is None:
        log.warning("The saved wall calibration in %s can't be used; say calibrate the wall to set it up again.",
                    path.name)
    return saved


def _parse(data: object) -> Saved | None:
    if not isinstance(data, dict) or data.get("v") != VERSION:
        return None
    corners, screen = data.get("corners"), data.get("screen")
    if not isinstance(corners, list) or len(corners) != 4 or not isinstance(screen, list) or len(screen) != 4:
        return None
    points = []
    for c in corners:
        if not isinstance(c, list) or len(c) != 2 or not all(_number(n) and math.isfinite(n) for n in c):
            return None
        points.append((float(c[0]), float(c[1])))
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in screen):
        return None
    left, top, right, bottom = screen
    if right <= left or bottom <= top:
        return None
    check_corners(points)  # raises CalibrationError when they don't make a proper shape
    return Saved((points[0], points[1], points[2], points[3]), (left, top, right, bottom))


def _number(n: object) -> bool:
    return isinstance(n, (int, float)) and not isinstance(n, bool)
