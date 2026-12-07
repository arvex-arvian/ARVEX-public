"""ARVEX across all the screens: one stream of sand sweeps through them, then the face appears where it ends.

Split by #1729: the plan and the sand's route in `screens_plan.py`, the saved choices in `screens_saved.py`,
closing and the spoken choices in `screens_choices.py`, the spoken command in `screens_command.py`. Every name
that moved is imported back here, so `from arvex.screens import X` keeps working.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .monitors import Monitor
from .screens_choices import (  # noqa: F401
    SAID_ALL,
    SAID_ALL_OFF,
    SAID_ALREADY_ALL,
    SAID_ALREADY_SINGLE,
    SAID_CANT_CLOSE_ALL,
    SAID_NO_OTHERS,
    SAID_SINGLE,
    _running,
    _ScreenChoices,
)
from .screens_command import (  # noqa: F401
    _ALL,
    _EVERY,
    _MANY,
    _MAX_WORDS,
    _OFF,
    _QUESTION_STARTS,
    _SCREEN,
    _SINGLE,
    screens_command,
)
from .screens_plan import (  # noqa: F401
    LEAD_MS,
    SAVED_FILE,
    SCREEN_MODES,
    STEP_MS,
    WAKE_LEAD_MS,
    ScreenPlan,
    _head_unit,
    face_emitter,
    parse_order,
    plan_screens,
    sweep_query,
    sweep_route,
)
from .screens_saved import (  # noqa: F401
    _read_saved,
    load_saved,
    load_saved_browser,
    load_saved_face,
    load_saved_tv,
    save_choice,
)

log = logging.getLogger(__name__)

# open_window(url, monitor, profile_name) -> a handle with .terminate(), or None if it didn't open
OpenWindow = Callable[[str, Monitor, str], object | None]


class Screens(_ScreenChoices):
    """Opens and closes the black screens. Spoken choices beat ARVEX_SCREENS."""

    def __init__(self, base_url: str, plan: ScreenPlan, open_window: OpenWindow, setting: str = "all",
                 saved_path: Path | None = None, clock: Callable[[], float] = time.time,
                 close_all: Callable[[], None] | None = None,
                 after_open: Callable[[], None] | None = None,
                 close_one: Callable[[int], None] | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.plan = plan
        self.open_window = open_window
        self.saved_path = saved_path
        self.clock = clock
        self.close_all = close_all  # also closes windows this run didn't open (left over from a crash)
        self.after_open = after_open  # runs in the background once the black screens are opening
        self.close_one = close_one  # closes one screen's window, also one an earlier run left open
        self.covered: set[int] = set()  # screens the console is on, so they get no side window
        self.route_face = ""  # set when the joined wake show's route picks the face screen (#1961)
        self.solo_face = ""  # with no face here (route_face "none"): the screen a solo face opens on (#1996)
        self.mode = load_saved(saved_path) or setting
        self.windows: list[object] = []
        self.by_number: dict[int, object] = {}
        self.wait_sand = False  # the windows opened next stay black until the wake show's sand (#2010)
        self.on = False  # the side screens are showing (not closed, asleep or single)
        self.sweep: tuple[list[tuple[int, int]], int, int] | None = None  # startup sand: route, start, end
        # The wake replay, a console command and the face watcher call in from different threads.
        self._lock = threading.RLock()

    @property
    def all(self) -> bool:
        return self.mode == "all" and bool(self.plan.black)

    def start(self) -> int | None:
        """Open the black screens with their effect. Returns when the face should appear (epoch ms)."""
        with self._lock:
            if not self.all:
                return None
            at = round(self.clock() * 1000) + LEAD_MS
            self._open_black(at, into_face=True)
            return at + len(self.plan.black) * STEP_MS

    def replay(self) -> int | None:
        """Play the sand again on the side screens that are still open (waking up), without reopening
        them; reopens them all when none is open. Returns when the sand reaches the face (epoch ms)."""
        with self._lock:
            if not self.all:
                return None
            open_now = [m for m in self.plan.black
                        if m.number in self.by_number and _running(self.by_number[m.number])]
            if not self.on or not open_now:
                return self.start()
            at = round(self.clock() * 1000) + WAKE_LEAD_MS
            end = at + len(self.plan.black) * STEP_MS
            self.sweep = (sweep_route(open_now, self.plan.face), at, end)
            return end

    def screens_sweep(self) -> dict | None:
        """The last sweep for the open side screens, which each know where they are themselves."""
        with self._lock:
            if self.sweep is None or len(self.sweep[0]) < 2:
                return None
            route, start, end = self.sweep
            return {"route": [list(p) for p in route], "from": start, "to": end}

    def face_query(self) -> str:
        """The face window's part of the last sand sweep, for its address, or "" when there is none."""
        sweep = self.face_sweep()
        if sweep is None:
            return ""
        route = [tuple(p) for p in sweep["route"]]
        return sweep_query(route, self.plan.face, sweep["from"], sweep["to"])

    def face_sweep(self) -> dict | None:
        """The face window's part of the last sand sweep, to send it on waking; None when there is none."""
        with self._lock:
            if self.sweep is None or self.plan.face is None or len(self.sweep[0]) < 2:
                return None
            route, start, end = self.sweep
            face = self.plan.face
            return {"route": [list(p) for p in route], "rect": [face.x, face.y, face.width, face.height],
                    "from": start, "to": end}

    def face_cue(self, to_ms: int) -> dict | None:
        """The face window's sand for the room show's wake (#1719): it comes in low on the face's screen and flows
        into the head at `to_ms` (epoch ms), as the overlay's sand reaches the face. None when there's no face."""
        face = self.plan.face
        if face is None:
            return None
        route = sweep_route([face], face)[2:]  # in low from the side, under the chin, into the head
        return {"route": [list(p) for p in route], "rect": [face.x, face.y, face.width, face.height],
                "from": to_ms - STEP_MS, "to": to_ms}

    def _open_black(self, at: int, into_face: bool = False) -> None:
        """`into_face` at startup and on waking, when the face is given its part of the sand too; a
        spoken "use all screens" leaves the face as it is, so the sand ends on the last side screen."""
        self.close()
        self.on = True
        shown = [m for m in self.plan.black if m.number not in self.covered]
        end = at + len(self.plan.black) * STEP_MS  # the face's time, even when the console covers a screen
        route = sweep_route(shown, self.plan.face if into_face else None)
        self.sweep = (route, at, end) if into_face else None
        for monitor in shown:
            self._open_one(monitor, sweep_query(route, monitor, at, end))
        log.info("Opened the side screens on %s", ", ".join(str(m.number) for m in shown) or "none")
        if self.after_open is not None:
            threading.Thread(target=self.after_open, name="arvex-side-screens", daemon=True).start()

    def _open_one(self, monitor: Monitor, sweep: str | None) -> None:
        """Open one side window; `sweep` is its part of the sand, None for just the landscape."""
        calm = f"calm=1&rect={monitor.x},{monitor.y},{monitor.width},{monitor.height}"  # rect: for sand on waking
        part = f"{calm}&wait=1" if self.wait_sand else sweep or calm
        url = f"{self.base_url}/static/screen.html?n={monitor.number}&{part}"
        window = self.open_window(url, monitor, str(monitor.number))
        if window is not None:
            self.windows.append(window)
            self.by_number[monitor.number] = window
