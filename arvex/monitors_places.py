"""Where the screens are: by number, by direction and in plain words. Split out of `arvex/monitors.py` (#1731).

`from arvex.monitors import X` keeps working for every name here.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .monitors import Monitor


def screen_by_number(monitors: list[Monitor], number: int) -> Monitor | None:
    """Screen `number` as Windows Settings numbers it (after `renumber`), or None if there's no such screen."""
    return next((m for m in monitors if m.number == number), None)


# Screen coordinates: y grows downward, so "up" is -1.
DIRECTIONS = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "up": (0.0, -1.0), "down": (0.0, 1.0)}


def screen_toward(monitors: list[Monitor], here: Monitor, direction: tuple[float, float]) -> Monitor | None:
    """The screen a flick or "throw it left" points at: the nearest other screen whose centre lies within
    60 degrees of `direction` (any length; a zero vector points nowhere). None when no screen is that way."""
    length = math.hypot(*direction)
    if not length or not math.isfinite(length):
        return None
    ux, uy = direction[0] / length, direction[1] / length
    cx, cy = here.x + here.width / 2, here.y + here.height / 2
    best, best_score = None, math.inf
    for m in monitors:
        if m == here:
            continue
        dx, dy = m.x + m.width / 2 - cx, m.y + m.height / 2 - cy
        d = math.hypot(dx, dy)
        if d == 0:
            continue
        cos = (dx * ux + dy * uy) / d
        if cos < 0.5:
            continue
        score = d / cos  # nearer and straighter wins
        if score < best_score:
            best, best_score = m, score
    return best


def missing_screen(monitors: list[Monitor]) -> str:
    """What ARVEX says when asked for a screen that isn't there."""
    if not monitors:
        return "I can't see your screens from here."
    if len(monitors) == 1:
        return "I only see one screen."
    numbers = sorted(m.number for m in monitors)
    if numbers == list(range(numbers[0], numbers[-1] + 1)):
        return f"I only see screens {numbers[0]} to {numbers[-1]}."
    return f"I only see screens {', '.join(map(str, numbers[:-1]))} and {numbers[-1]}."


def directions(monitors: list[Monitor]) -> dict[int, str]:
    """Where each screen sits, in plain words: "left", "top middle", "bottom middle", "right" (#235).

    Left, middle and right are the thirds of the whole desktop's width, by each screen's centre. A screen is
    "top" or "bottom" only when another screen sits above or below it, overlapping it side to side."""
    if not monitors:
        return {}
    left, right = min(m.x for m in monitors), max(m.x + m.width for m in monitors)
    third = (right - left) / 3
    out: dict[int, str] = {}
    for m in monitors:
        cx, cy = m.x + m.width / 2, m.y + m.height / 2
        across = "left" if cx < left + third else "right" if cx > right - third else "middle"
        stacked = [o for o in monitors if o is not m and o.x < m.x + m.width and m.x < o.x + o.width]
        up_down = ""
        if any(o.y + o.height / 2 > cy for o in stacked):
            up_down = "top"
        elif any(o.y + o.height / 2 < cy for o in stacked):
            up_down = "bottom"
        if up_down and across == "middle":
            out[m.number] = f"{up_down} middle"
        elif up_down:
            out[m.number] = f"{up_down} {across}"
        else:
            out[m.number] = across if len(monitors) > 1 else "only screen"
    return out


def describe(monitors: list[Monitor], names: dict[int, str] | None = None) -> str:
    """A table for --list-monitors, with each screen's place and nickname (ARVEX_MONITOR_NAMES)."""
    if not monitors:
        return "No monitors found (the layout can only be read on Windows)."
    names = names or {}
    places = directions(monitors)
    lines = ["Screen  Position        Size        Scaling  Place          Name      Notes"]
    for m in monitors:
        notes = ", ".join(n for n, on in (("main display", m.primary), ("portrait", m.portrait)) if on)
        lines.append(f"{m.number:<7} {f'{m.x}, {m.y}':<15} {f'{m.width} x {m.height}':<11} "
                     f"{round(m.scale * 100)}%{'':<4} {places.get(m.number, ''):<14} "
                     f"{names.get(m.number, '-'):<9} {notes}".rstrip())
    return "\n".join(lines)
