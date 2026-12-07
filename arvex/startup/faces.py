"""The face and the side screens: opening them at start-up and closing them when the face goes."""

from __future__ import annotations

import asyncio
import logging
import os

from ..config import Settings
from ..hub import UIHub
from ..launcher import close_screen_windows, hide_screens_from_taskbar, open_face, open_screen_window
from ..monitors import list_monitors, renumber, window_spot
from ..screens import SAVED_FILE as SCREENS_SAVED_FILE
from ..screens import Screens, load_saved_face, parse_order, plan_screens
from .face_route import NO_FACE, route_face_screen, solo_face_screen

log = logging.getLogger("arvex")

OLD_WINDOWS_CLOSE_SECONDS = 1.0
FACE_RECONNECT_SECONDS = 6.0  # an open face retries at least every 5 s (the 5000 ms cap in web/app.js)


async def close_screens_when_face_closes(hub: UIHub, screens: Screens, grace: float = FACE_RECONNECT_SECONDS,
                                         poll: float = 0.5) -> None:
    """Close the side screens once the face window is closed (it stays disconnected past `grace`).

    A face that reloads or reconnects after a hiccup comes back well within `grace`, so only a
    face that is really gone takes the side screens with it.
    """
    loop = asyncio.get_running_loop()
    seen = False
    gone_since: float | None = None
    while True:
        await asyncio.sleep(poll)
        if getattr(screens, "route_face", "") == NO_FACE:  # no face here on purpose: the other laptop has it (#1996)
            seen, gone_since = False, None
            continue
        if hub.has_clients:
            seen, gone_since = True, None
            continue
        if not seen or not screens.windows:
            continue
        gone_since = gone_since if gone_since is not None else loop.time()
        if loop.time() - gone_since >= grace:
            log.info("The face was closed, so ARVEX closes the side screens too.")
            await asyncio.to_thread(screens.close)
            gone_since = None


async def face_reconnected(hub: UIHub, since: float, grace: float = FACE_RECONNECT_SECONDS) -> bool:
    """Wait until `grace` seconds after `since` for an already-open face to reconnect."""
    loop = asyncio.get_running_loop()
    while not hub.has_clients and loop.time() < since + grace:
        await asyncio.sleep(0.2)
    return hub.has_clients


def build_screens(settings: Settings) -> Screens:
    monitors = renumber(list_monitors(), parse_order(settings.screen_numbers))
    saved_face = load_saved_face(settings.db_path.parent / SCREENS_SAVED_FILE)  # "move to screen 2" (#236)
    route_face = route_face_screen(os.environ, monitors)  # the joined wake show's route beats both (#1961)
    face_screen_before_route = str(saved_face) if saved_face else settings.face_screen
    face_screen = route_face or face_screen_before_route
    plan = plan_screens(monitors, face_screen, parse_order(settings.screen_order))
    if route_face == NO_FACE:
        log.info("Screens: %d found; no face here, side screens in order: %s",
                 len(plan.monitors), ", ".join(str(m.number) for m in plan.black) or "none")
    elif plan.face is None:
        log.info("Couldn't read the screen layout, so the face opens wherever the browser puts it.")
    else:
        black = ", ".join(str(m.number) for m in plan.black) or "none"
        log.info("Screens: %d found; face on %d, black screens in order: %s (ARVEX_SCREENS=%s)",
                 len(plan.monitors), plan.face.number, black, settings.screens)

    def open_black(url: str, monitor, profile_name: str):
        # The current layout, not the start-up one: a face move reads the screens again (a TV plugged in, #82).
        return open_screen_window(url, monitor, list(screens.plan.monitors), profile_name)

    screens = Screens(settings.ui_url, plan, open_black, settings.screens,
                      settings.db_path.parent / SCREENS_SAVED_FILE, close_all=close_screen_windows,
                      after_open=hide_screens_from_taskbar,
                      close_one=lambda number: close_screen_windows(screen=number))
    screens.route_face = route_face or ""
    if route_face == NO_FACE:  # where a solo face opens if the other laptop's ARVEX never answers (#1996)
        screens.solo_face = solo_face_screen(os.environ, monitors) or face_screen_before_route
    if route_face and screens.mode != "all":  # the joined show covers every screen with ARVEX's own (#1976)
        log.info("Screens: using all screens while the joined wake show is on (it was %s)", screens.mode)
        screens.mode = "all"
    if screens.mode != settings.screens:  # a spoken choice beats .env, which otherwise reads as ignored
        log.info("Screens: using %s, as you last said (saved in %s); ARVEX_SCREENS=%s is ignored until you "
                 "say \"use all screens\" or \"use one screen\".", screens.mode, SCREENS_SAVED_FILE, settings.screens)
    # With ARVEX_CONSOLE_AT_START the console is maximised on its screen at launch, so no side window goes there.
    console = str(getattr(settings, "console_screen", "") or "")
    if getattr(settings, "console_at_start", False) and console.isdecimal():
        screens.covered.add(int(console))
    return screens


def open_face_on_screens(settings: Settings, screens: Screens, fullscreen: bool, demo: bool = False,
                         fps: bool = False, wait_sand: bool | None = None) -> None:
    """The startup sequence: the sand sweeps through the other screens, then the face appears where it ends.

    `fps` (from --debug) shows the face's frame rate in its corner and logs it here once a minute. `wait_sand` keeps
    the windows black until the joined wake show's sand; None waits whenever the route placed the face. A reopen with
    no show to come (the solo face, #1996) passes False, or it would stay black for minutes.
    """
    shown = bool(getattr(screens, "route_face", "")) if wait_sand is None else wait_sand
    screens.wait_sand = shown  # the joined wake show sends the sand later (#2010)
    try:
        face_at = screens.start()
    finally:
        screens.wait_sand = False
    if getattr(screens, "route_face", "") == NO_FACE:  # the other laptop has the face in the joined wake show (#1961)
        log.info("Not opening a face window here: the wake show's face is on the other laptop.")
        return
    face_at = None if shown else face_at  # the joined wake show: the face waits for its sand (24 Nov)
    sweep = screens.face_query() if face_at is not None else ""
    query = [name for name, on in (("demo", demo), (f"at={face_at}", face_at is not None), (sweep, bool(sweep)),
                                   ("wait=1", shown),
                                   ("fps", fps)) if on]
    url = settings.ui_url + (f"?{'&'.join(query)}" if query else "")
    face = screens.plan.face
    position = window_spot(face, list(screens.plan.monitors)) if face is not None else None
    if face is not None:
        log.info("Opening the face on screen %d", face.number)
    open_face(url, fullscreen=fullscreen, position=position)
