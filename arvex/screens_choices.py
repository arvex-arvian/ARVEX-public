"""Closing side screens and the spoken screen choices (cover, uncover, move the face, all or single).
Moved from screens.py (#1729).

`Screens` (screens.py) inherits `_ScreenChoices`; its `__init__` sets every attribute these methods use.
"""

from __future__ import annotations

import logging
import threading

from .monitors import Monitor, directions, missing_screen, plain_name
from .screens_plan import LEAD_MS, plan_screens
from .screens_saved import save_choice

log = logging.getLogger("arvex.screens")  # one logger name for the screens, as before

SAID_ALL = "All screens on."
SAID_ALREADY_ALL = "I'm already on all your screens."
SAID_SINGLE = "Back to one screen."
SAID_ALREADY_SINGLE = "I'm already on one screen."
SAID_NO_OTHERS = "I can only find one screen."
SAID_ALL_OFF = "Closing all my screens. Say Arvex when you want them back."
SAID_CANT_CLOSE_ALL = "I can't close my screens from here."


class _ScreenChoices:
    def cover(self, number: int) -> None:
        """The console now fills screen `number`: close that screen's side window and keep it closed."""
        with self._lock:
            self._cover(number)

    def _cover(self, number: int) -> None:
        self.covered.add(number)
        window = self.by_number.pop(number, None)
        if window is not None:
            self.windows = [w for w in self.windows if w is not window]
            try:
                window.terminate()
            except Exception as exc:  # already closed by hand
                log.debug("Couldn't close screen %d's window: %s", number, exc)
        if self.close_one is not None:
            try:
                self.close_one(number)
            except Exception as exc:
                log.warning("Couldn't close screen %d's side window (%s).", number, exc)

    def uncover(self, number: int) -> None:
        """The console left screen `number`: give it its side window back (with the landscape, no effect)."""
        with self._lock:
            self._uncover(number)

    def _uncover(self, number: int) -> None:
        self.covered.discard(number)
        monitor = next((m for m in self.plan.black if m.number == number), None)
        if monitor is not None and self.all and self.on and number not in self.by_number:
            self._open_one(monitor, None)
            if self.after_open is not None:
                threading.Thread(target=self.after_open, name="arvex-side-screens", daemon=True).start()

    def close(self) -> None:
        with self._lock:
            self._close()

    def _close(self) -> None:
        self.on = False
        for window in self.windows:
            try:
                window.terminate()
            except Exception as exc:  # already closed by hand
                log.debug("Couldn't close a black screen: %s", exc)
        self.windows = []
        self.by_number = {}
        if self.close_all is not None:
            try:
                self.close_all()
            except Exception as exc:  # leftover windows are a nicety; never stop ARVEX over them
                log.warning("Couldn't close ARVEX's old black screens (%s).", exc)

    def which_face(self, names: dict[int, str] | None = None) -> str:
        """"Which screen are you on?" (#237): the number and the screen's nickname (`names`, from
        ARVEX_MONITOR_NAMES) or else its place, "I'm on screen 2, the top middle one." (#1964)."""
        with self._lock:
            face = self.plan.face
            if face is None:
                return "I can't tell which screen I'm on."
            if names and face.number in names:
                return f"I'm on screen {face.number}, the {plain_name(names[face.number])} screen."
            place = directions(list(self.plan.monitors)).get(face.number, "")
            if place and place != "only screen":
                return f"I'm on screen {face.number}, the {place} one."
            return f"I'm on screen {face.number}."

    def move_face(self, number: int, monitors: list[Monitor] | None = None) -> str | None:
        """Plan the face on screen `number` and remember it (#236, #237). Returns what to say when it can't
        move (no such screen, already there), or None when the face should now be reopened on that screen.

        `monitors` is the layout just read, so a screen plugged in after start-up (a TV, #82) can be used;
        without it (or when it's empty because it couldn't be read) the start-up layout is used."""
        with self._lock:
            monitors = list(monitors) if monitors else list(self.plan.monitors)
            if not any(m.number == number for m in monitors):
                return missing_screen(monitors)
            if self.plan.face is not None and self.plan.face.number == number:
                save_choice(self.saved_path, face=number)
                return f"I'm already on screen {number}."
            order = [m.number for m in self.plan.black]
            self.plan = plan_screens(monitors, str(number), order, tuple(sorted(self.covered)))
            save_choice(self.saved_path, face=number)
            log.info("Face moved to screen %d (saved for next time).", number)
            return None

    def place_route_face(self, target: str) -> None:
        """The wake show's face watcher (#1996): plan the face on screen `target`, or none (`"none"`), without saving
        it as a spoken choice. Under the lock, so a spoken "move to screen 2" can't overwrite it halfway."""
        with self._lock:
            order = [m.number for m in self.plan.black]
            self.plan = plan_screens(list(self.plan.monitors), target, order, tuple(sorted(self.covered)))
            self.route_face = target

    def change(self, request: str) -> str:
        """Act on "all" or "single" and say what happened."""
        with self._lock:
            return self._change(request)

    def _change(self, request: str) -> str:
        if request == "all":
            if not self.plan.black:
                return SAID_NO_OTHERS
            self.windows = [w for w in self.windows if _running(w)]
            was = self.mode == "all" and self.windows
            self.mode = "all"
            save_choice(self.saved_path, mode=self.mode)
            if was:
                return SAID_ALREADY_ALL
            self._open_black(round(self.clock() * 1000) + LEAD_MS)
            return SAID_ALL
        was_single = self.mode == "single" and not any(_running(w) for w in self.windows)
        self.mode = "single"
        save_choice(self.saved_path, mode=self.mode)
        self.close()
        return SAID_ALREADY_SINGLE if was_single else SAID_SINGLE


def _running(window: object) -> bool:
    """False once a black screen's browser has gone (closed by hand with Alt+F4)."""
    poll = getattr(window, "poll", None)
    return poll is None or poll() is None
