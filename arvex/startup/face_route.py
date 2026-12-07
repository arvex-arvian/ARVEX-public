"""Where the face opens while the joined wake show is on (#1961, part of #1719).

The show's route (`config/room-show/screens.json`, `shows.wake.face`) ends the sand on one screen of one laptop, so
with the joined show on (`ARVEX_SHOW_ROLE` set up and the wake show switched on) the route, not
`ARVEX_FACE_SCREEN` or a spoken "move to screen 2", picks the face screen. The laptop that owns that screen opens
the face there at once, whatever the start order. The other one starts with no face window, only its side screens,
and waits for the owner's ARVEX (`face_wait.py`, #1996): its solo face (`solo_face` in the route) opens only when the
owner doesn't answer in time. When the route can't place the face (no usable route, this PC's host unknown, its face
screen not plugged in) the face goes where it always did, and one log line says why. With the show off or solo
nothing changes.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..monitors import Monitor
from ..skills._sand_route import HOSTS, ROUTE_FILE, load_route, local_screens, pick_host
from ..skills.room_show import joined_show_on

log = logging.getLogger("arvex")

NO_FACE = "none"  # the face screen when the other laptop has the face: no face window on this PC
_FALLBACK = "so the face opens on ARVEX_FACE_SCREEN as before"


def route_face_screen(env: Mapping[str, str], monitors: Sequence[Monitor], saved_file: Path | None = None,
                      route_file: Path = ROUTE_FILE) -> str | None:
    """The face screen the route gives this PC: a screen number, `NO_FACE` when the other laptop owns the face, or
    None when the route doesn't decide (show off or solo; or it can't place the face, then one log line says why)."""
    if not joined_show_on(env, saved_file):
        return None
    route = load_route(route_file)
    if route is None:
        log.info("Wake show: no usable route, %s", _FALLBACK)
        return None
    host = env.get("ARVEX_SHOW_HOST", "").strip().lower()
    host = host if host in HOSTS else pick_host(route, monitors)
    if not host:
        log.info("Wake show: can't tell which laptop this is (ARVEX_SHOW_HOST), %s", _FALLBACK)
        return None
    face = route["shows"]["wake"]["face"]
    owner = host_of(route, face)
    if owner != host:  # #1996: no answer at start no longer means solo; face_wait.py keeps asking
        log.info("Wake show: the face opens on %s's %s screen (the route), so this PC opens no face window while "
                 "it waits for %s's ARVEX", owner.upper(), face, owner.upper())
        return NO_FACE
    number = _screen_number(route, host, monitors, face)
    if number is None:
        log.info("Wake show: the route's face screen %s isn't plugged in, %s", face, _FALLBACK)
        return None
    log.info("Wake show: the face opens on screen %s, the route's %s screen", number, face)
    return number


def solo_face_screen(env: Mapping[str, str], monitors: Sequence[Monitor], route_file: Path = ROUTE_FILE) -> str | None:
    """The screen number of the route's solo face on this PC, opened when the other laptop's ARVEX doesn't answer;
    None (one log line) when the route has none here, so the face would open on ARVEX_FACE_SCREEN."""
    route = load_route(route_file)
    host = env.get("ARVEX_SHOW_HOST", "").strip().lower()
    host = host if host in HOSTS or route is None else pick_host(route, monitors)
    if route is None or not host:
        return None
    solo = route["shows"]["wake"].get("solo_face", route["shows"]["wake"]["face"])
    number = _screen_number(route, host, monitors, solo) if host_of(route, solo) == host else None
    if number is None:
        log.info("Wake show: the solo face %s isn't on this PC, so a solo face opens on ARVEX_FACE_SCREEN", solo)
    return number


def face_owner(route_file: Path = ROUTE_FILE) -> str:
    """The laptop the route ends the wake show's sand on ("dilshan"), or "" without a usable route."""
    route = load_route(route_file)
    return host_of(route, route["shows"]["wake"]["face"]) if route is not None else ""


def host_of(route: dict, screen: str) -> str:
    return next(s["host"] for s in route["screens"] if s["id"] == screen)


def _screen_number(route: dict, host: str, monitors: Sequence[Monitor], screen: str) -> str | None:
    rect = local_screens(route, host, monitors).get(screen)
    monitor = next((m for m in monitors if (m.x, m.y, m.width, m.height) == rect), None)
    return str(monitor.number) if monitor is not None else None
