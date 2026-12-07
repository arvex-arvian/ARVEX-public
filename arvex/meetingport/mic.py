"""Mute Dilshan's mic for the meeting while ARVEX covers him, then put it back exactly as it was (#1473).

Mode "app" (the default) mutes only the browser's microphone sessions (Chrome, Edge: `ARVEX_MEETINGPORT_APPS`),
never ARVEX's own, so the meeting hears silence and ARVEX still hears "I'm back". Mode "endpoint" mutes the
microphone device itself, which also deafens ARVEX; it is the fallback when the browser's sessions can't be
read, or chosen with `ARVEX_MEETINGPORT_MIC=endpoint`. "off" leaves the mic alone.

Only what was unmuted gets muted, and only that is unmuted again, so a mic that was already muted stays muted.
What to unmute is saved before anything changes (`data/meetingport.json`: app names, process ids and device
ids only), so a crash while covered is put right by `recover()` at the next start. Every call blocks (COM on
Windows) and runs in a worker thread; none of them raises.

The mute types live in `mic_types.py`, the put-back and saved file in `mic_saved.py` and the Windows mixer in
`mic_windows.py` (#1739); they are imported back here, so `from arvex.meetingport.mic import X` still works.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from pathlib import Path

from .mic_saved import _SavedMutes, _strings
from .mic_types import CaptureMixer, MuteResult, NoMixer  # noqa: F401
from .mic_windows import WindowsCaptureMixer, make_mixer  # noqa: F401

log = logging.getLogger(__name__)

SAVED_FILE = "meetingport.json"  # in the data folder next to arvex.db
MODES = ("app", "endpoint", "off")
DEFAULT_APPS = ("chrome.exe", "msedge.exe")
LOCK_WAIT = 1.0  # seconds a call waits for an earlier one stuck in COM


class MicGuard(_SavedMutes):
    def __init__(self, mixer: CaptureMixer, apps: tuple[str, ...] = DEFAULT_APPS, saved_path: Path | None = None,
                 mode: str = "app") -> None:
        self.mixer = mixer
        self.apps = tuple(a.lower() for a in apps)
        self.saved_path = saved_path
        self.mode = mode if mode in MODES else "app"
        self._lock = threading.Lock()
        self._active: MuteResult | None = None  # set from cover() until restore()
        self._apps: list[str] = []  # the browser sessions ARVEX muted
        self._seen: set[str] = set()  # every browser session seen while covered, muted by ARVEX or not
        self._endpoints: list[str] = []  # the devices ARVEX muted

    @contextlib.contextmanager
    def _held(self):
        if not self._lock.acquire(timeout=LOCK_WAIT):
            raise TimeoutError("an earlier mute is still running")
        try:
            yield
        finally:
            self._lock.release()

    @property
    def active(self) -> MuteResult | None:
        return self._active

    def cover(self) -> MuteResult:
        """Mute the mic for the meeting. Already covering: what the first cover did. Never raises."""
        try:
            with self._held():
                if self._active is not None:
                    return self._active
                if self.mode == "off":
                    result = MuteResult("none", False)
                elif self.mode == "app":
                    result = self._cover_apps()
                    if result is None:
                        result = self._cover_endpoints()
                else:
                    result = self._cover_endpoints()
                self._active = result
                return result
        except Exception as exc:  # noqa: BLE001 - a stuck COM call: say the mic is still on
            log.warning("Meetingport: couldn't mute the mic (%s)", type(exc).__name__)
            return MuteResult("none", False)

    def _cover_apps(self) -> MuteResult | None:
        """Mute the browser's sessions; None when they can't be read at all (then the device is muted)."""
        try:
            sessions = self.mixer.app_sessions(self.apps)
        except Exception as exc:  # noqa: BLE001 - COM, no device, a changed pycaw API
            log.warning("Meetingport: can't reach the browser's mic (%s); muting the mic itself", type(exc).__name__)
            return None
        self._seen = {key for key, _ in sessions}
        was_muted = bool(sessions) and all(muted for _, muted in sessions)
        ok = self._mute_apps([key for key, muted in sessions if not muted])
        return MuteResult("app" if ok else "none", was_muted)

    def _mute_apps(self, keys: list[str]) -> bool:
        if not keys:
            return True
        self._apps.extend(keys)
        self._save()  # before any change, so a crash can still be undone
        ok = True
        for key in keys:
            try:
                self.mixer.set_app_mute(key, True)
            except Exception as exc:  # noqa: BLE001 - that session closed, or COM failed
                self._apps.remove(key)
                ok = False
                log.warning("Meetingport: couldn't mute one browser mic (%s)", type(exc).__name__)
        self._save()
        return ok

    def _cover_endpoints(self) -> MuteResult:
        try:
            devices = self.mixer.endpoints()
        except Exception as exc:  # noqa: BLE001
            log.warning("Meetingport: can't reach the mic (%s); it stays on", type(exc).__name__)
            return MuteResult("none", False)
        if not devices:
            return MuteResult("none", False)
        was_muted = all(muted for _, muted in devices)
        todo = [device for device, muted in devices if not muted]
        self._endpoints.extend(todo)
        self._save()
        ok = True
        for device in todo:
            try:
                self.mixer.set_endpoint_mute(device, True)
            except Exception as exc:  # noqa: BLE001
                self._endpoints.remove(device)
                ok = False
                log.warning("Meetingport: couldn't mute a mic (%s)", type(exc).__name__)
        self._save()
        return MuteResult("endpoint" if ok else "none", was_muted)

    def sweep(self) -> int:
        """While covering in app mode: mute browser mic sessions that opened since. How many; never raises."""
        try:
            with self._held():
                if self._active is None or self._active.how != "app":
                    return 0
                sessions = self.mixer.app_sessions(self.apps)
                new = [key for key, muted in sessions if key not in self._seen and not muted]
                self._seen.update(key for key, _ in sessions)
                if not new:
                    return 0
                before = len(self._apps)
                if not self._mute_apps(new):
                    log.warning("Meetingport: a new browser mic couldn't be muted")
                return len(self._apps) - before
        except Exception as exc:  # noqa: BLE001
            log.debug("Meetingport: mic check failed (%s)", type(exc).__name__)
            return 0

    def restore(self) -> bool:
        """Unmute what cover() muted, nothing else. True when all of it is back; idempotent, never raises."""
        try:
            with self._held():
                self._active = None
                self._seen = set()
                return self._put_back()
        except Exception as exc:  # noqa: BLE001
            log.warning("Meetingport: couldn't put the mic back (%s)", type(exc).__name__)
            return False

    def recover(self) -> bool:
        """At start-up: unmute what a crash while covered left muted. Never raises."""
        data = self._read()
        apps, devices = _strings(data.get("apps")), _strings(data.get("endpoints"))
        if not apps and not devices:
            return True
        try:
            with self._held():
                self._apps, self._endpoints = apps, devices
                ok = self._put_back()
                if ok:
                    log.info("Meetingport: put the mic back after ARVEX stopped while covering.")
                return ok
        except Exception as exc:  # noqa: BLE001
            log.warning("Meetingport: couldn't put the mic back after a restart (%s)", type(exc).__name__)
            return False
