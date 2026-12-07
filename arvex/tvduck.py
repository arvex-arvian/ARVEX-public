"""Turn the show down while Dilshan talks to ARVEX, then put it back (#85).

When ARVEX wakes (wake word or hotkey) while the PC is playing sound, every other app's mixer level goes down
to `percent`; when the turn ends it goes back. ARVEX's own sessions (its process and its children, such as the
face's WebView2) are left alone, so the reply stays loud while the show is quiet. Master volume is never
touched, so a spoken "volume 50" during the turn stays as it is.

Nothing blocks the event loop here because nothing here is async: `Assistant.run` calls `duck()` and `restore()`
in worker threads. The levels to put back are saved before anything changes, so a crash or a kill mid-turn is
undone by `recover()` at the next start. Only app names and numbers are saved: no audio, no text, no titles.

The app volumes live in `tvduck_volumes.py` and the saved file in `tvduck_saved.py` (#1731); every name is
imported back here. `LOCK_WAIT` and `make_volumes` stay here: tests patch them on this module.
"""

from __future__ import annotations

import contextlib
import logging
import sys
import threading
from pathlib import Path

from .media import MediaProbe
from .tvduck_saved import SavedDuck, _app, _Ducked, _entries
from .tvduck_volumes import NoSessions, SessionVolumes, WindowsSessionVolumes

log = logging.getLogger(__name__)

SAVED_FILE = "tv_duck.json"  # in the data folder next to arvex.db
DEFAULT_PERCENT = 20
LOCK_WAIT = 0.5  # seconds a duck, restore or recovery waits for an earlier call that is stuck in COM
SAME = 0.01  # a level within this of what ARVEX set is still ARVEX's; anything else Dilshan changed


class TvDuck(SavedDuck):
    """Ducks the other apps for one turn. `duck()` and `restore()` never raise and run one at a time."""

    def __init__(self, volumes: SessionVolumes, probe: MediaProbe | None, saved_path: Path | None,
                 default_on: bool = True, percent: int = DEFAULT_PERCENT) -> None:
        self.volumes = volumes
        self.probe = probe  # None until the Assistant hands it the PC's media probe: never ducks without one
        self.saved_path = saved_path
        self.level = min(100, max(0, int(percent))) / 100
        self.on = default_on
        self._ducked: list[_Ducked] = []
        self._left: list[_Ducked] = []  # read from the file at start: a turn a crash or kill cut short
        self._lock = threading.Lock()  # duck, restore and recover come from worker threads; held across COM calls
        self._file_lock = threading.Lock()  # the flag and the saved file only: never held across a COM call
        data = self._read()
        if isinstance(data.get("on"), bool):
            self.on = data["on"]  # a choice said by voice wins over ARVEX_TV_DUCK
        self._left = _entries(data.get("restore"))

    def set_on(self, on: bool) -> bool:
        """Switch and save. False when it was already that way."""
        with self._file_lock:  # not `_lock`: a stuck COM call must not hang the voice command
            if on == self.on:
                return False
            self.on = on
        self._save()
        return True

    @contextlib.contextmanager
    def _held(self):
        """`_lock`, or give up after LOCK_WAIT: one hung COM call costs one thread, not every later turn's."""
        if not self._lock.acquire(timeout=LOCK_WAIT):
            raise TimeoutError("an earlier sound call is still running")
        try:
            yield
        finally:
            self._lock.release()

    def duck(self) -> int:
        """Turn down every other app that is louder than the duck level. How many it turned down; never raises.

        Does nothing while off, or unless the probe says sound is playing (`None`, "can't tell", is a no).
        Already ducked (a cut-in started the next turn) keeps what it saved and only adds new apps.
        """
        try:
            with self._held():
                probe = self.probe
                if not self.on or probe is None or probe.playing() is not True:
                    return 0
                known = {d.key for d in self._ducked}
                new = []
                for key, level, muted in self.volumes.others():
                    if key not in known and not muted and level > self.level + SAME:
                        known.add(key)  # one entry per key, so a restore can't give two sessions one level
                        new.append(_Ducked(key, float(level), bool(muted), self.level))
                if not new:
                    return 0
                self._ducked.extend(new)
                self._save()  # before any change, so a crash mid-turn can still be undone
                done = 0
                for entry in new:
                    try:
                        self.volumes.set(entry.key, self.level)
                        done += 1
                    except Exception as exc:  # the app closed, COM error: nothing of it to put back
                        self._ducked.remove(entry)
                        log.debug("Couldn't turn an app down (%s)", type(exc).__name__)
                if done < len(new):
                    self._save()
                log.debug("Ducked %d apps", done)
                return done
        except Exception as exc:  # COM error, no device, a changed pycaw API: the turn goes on as usual
            log.warning("Couldn't turn the other sound down (%s)", type(exc).__name__)
            return 0

    def restore(self) -> int:
        """Put back what `duck()` turned down, unless Dilshan changed it since. How many; never raises, idempotent."""
        try:
            with self._held():
                if not self._ducked:
                    return 0
                entries, self._ducked = self._ducked, []
                done = self._put_back(entries, by_app=False)
                self._save()
                return done
        except Exception as exc:
            log.warning("Couldn't put the other sound back (%s)", type(exc).__name__)
            return 0

    def recover(self) -> int:
        """At start-up: put back what a crashed or killed turn left turned down, matched by app name. Never raises."""
        try:
            with self._held():
                if not self._left:
                    return 0
                entries, self._left = self._left, []
                try:
                    done = self._put_back(entries, by_app=True)
                finally:
                    self._save()  # cleared in any case: a broken entry must not come back on every start
                if done:
                    log.info("Put the sound of %d apps back after ARVEX stopped mid-turn.", done)
                return done
        except Exception as exc:
            log.warning("Couldn't put the sound back after a restart (%s)", type(exc).__name__)
            return 0

    @property
    def ducked(self) -> bool:
        return bool(self._ducked)

    def _put_back(self, entries: list[_Ducked], by_app: bool) -> int:
        now = self.volumes.others()
        done = changed = 0
        seen: set[str] = set()  # after a restart one app name can match several saved entries: put each back once
        for entry in entries:
            for key, level, muted in now:
                if key in seen or (_app(key) if by_app else key) != (entry.app if by_app else entry.key):
                    continue
                seen.add(key)
                if abs(level - entry.set) > SAME or bool(muted) != entry.muted:
                    changed += 1  # moved or muted by hand since (or the device changed): leave it
                    continue
                try:
                    self.volumes.set(key, entry.level)
                    done += 1
                except Exception as exc:
                    log.debug("Couldn't put an app back (%s)", type(exc).__name__)
        if changed:
            log.info("Left %d apps as they are: their sound was changed during the turn.", changed)
        return done


def make_volumes() -> SessionVolumes:
    """The real app volumes on Windows with pycaw, else none to turn down."""
    if sys.platform != "win32":
        return NoSessions()
    try:
        import pycaw.pycaw  # noqa: F401
    except ImportError:
        return NoSessions()
    return WindowsSessionVolumes()  # pragma: no cover  (Windows only)
