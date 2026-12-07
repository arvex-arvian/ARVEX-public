"""Which screen gets the face, the order of the others, and the route the sand sweeps. Moved from screens.py (#1729)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from .monitors import Monitor

log = logging.getLogger("arvex.screens")  # one logger name for the screens, as before

SCREEN_MODES = ("all", "single")  # what ARVEX_SCREENS may be
SAVED_FILE = "screens.json"  # the last spoken choice, in the data folder next to arvex.db
LEAD_MS = 3000  # time for the browsers to open before the sand starts
STEP_MS = 1500  # time the sand takes from one screen to the next
WAKE_LEAD_MS = 1200  # on waking the side screens are already open; they check for new sand every 0.5 s


@dataclass(frozen=True)
class ScreenPlan:
    face: Monitor | None  # where the face goes; None when the layout is unknown
    black: tuple[Monitor, ...]  # the other screens, in the order their effect plays
    monitors: tuple[Monitor, ...] = ()  # every screen


def parse_order(text: str) -> list[int]:
    """[4, 3, 1] for "4,3,1". Anything that isn't a number is skipped."""
    return [int(part) for part in re.split(r"[\s,]+", text.strip()) if part.isdecimal()]


def plan_screens(monitors: list[Monitor], face_screen: str = "2", order: list[int] | None = None,
                 skip: tuple[int, ...] = ()) -> ScreenPlan:
    """Which screen shows the face and the order the others play the startup effect in.

    `face_screen` is a screen number, "main", or "none" (no face on this PC: the other laptop has it in the
    joined wake show, #1961; every screen is a side screen). A screen that isn't plugged in falls back to
    the main display. Screens left out of `order` follow it, highest number first. Screens in
    `skip` (the console's) get no side window.
    """
    if not monitors:
        return ScreenPlan(None, ())
    main = next((m for m in monitors if m.primary), monitors[0])
    by_number = {m.number: m for m in monitors}
    face = by_number.get(int(face_screen)) if face_screen.isdecimal() else None
    if face is None and face_screen != "none":
        if face_screen != "main":
            log.info("There is no screen %s, so the face opens on the main display (screen %d).",
                     face_screen, main.number)
        face = main
    others = [m for m in monitors if m is not face and m.number not in skip]
    wanted = [by_number[n] for n in dict.fromkeys(order or []) if n in by_number and by_number[n] in others]
    rest = sorted((m for m in others if m not in wanted), key=lambda m: -m.number)
    return ScreenPlan(face, (*wanted, *rest), tuple(monitors))


def sweep_route(screens: list[Monitor], face: Monitor | None) -> list[tuple[int, int]]:
    """The points the sand passes, in desktop pixels: up from the bottom of the first screen,
    through the middle of each screen in turn, then low across the face's screen from the side
    it came in, then up through the neck into the middle of the head, where the face's swirl-in
    starts, so the face forms out of the same stream."""
    if not screens:
        return []
    first = screens[0]
    points = [(first.x + first.width // 2, first.y + first.height * 9 // 10)]
    points += [(m.x + m.width // 2, m.y + m.height // 2) for m in screens]
    if face is not None:
        last = screens[-1]
        side = 1 if last.x + last.width / 2 > face.x + face.width / 2 else -1
        # A route choice, not the face's layout: low and a third of the way in, clear of the head and shoulders.
        points.append((face.x + round(face.width * (0.5 + 0.32 * side)), face.y + round(face.height * 0.85)))
        head_x, head_y = face_emitter(face)
        points.append((head_x, head_y + round(_head_unit(face))))  # under the chin
        points.append((head_x, head_y))
    return points


def _head_unit(face: Monitor) -> float:
    """The face's head size in pixels on its screen, as Face.resize() in web/face.js works it out."""
    return min(face.height * 0.49, face.width * 0.5)


def face_emitter(face: Monitor) -> tuple[int, int]:
    """Where the face's swirl-in starts when the sand flows in, the middle of the head: TOKENS.sandEmitter
    in web/face.js, placed with the same head size and centre as Face.resize() there."""
    centre_y = max(face.height * 0.376, face.height - 1.45 * _head_unit(face))
    return face.x + face.width // 2, face.y + round(centre_y)


def sweep_query(route: list[tuple[int, int]], monitor: Monitor, start: int, end: int) -> str:
    """What one window needs to draw its part of the sand: the route, where the window is, and when."""
    points = ";".join(f"{x},{y}" for x, y in route)
    return f"route={points}&rect={monitor.x},{monitor.y},{monitor.width},{monitor.height}&from={start}&to={end}"
