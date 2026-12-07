"""Close ARVEX's own windows in-process and wait until they are really gone (#1964: the face moves in under 1 s).

`launcher.close_screen_windows` starts PowerShell to find and stop the windows (about a second on its own), and the
face move then waited a fixed second more so WebView2 lets go of its profile. Here psutil finds the same windows
(Python running `-m arvex.appwindow`, matched as the PowerShell filter does), stops each one with the WebView2
processes under it, and waits (bounded) until all have exited. True means they are gone, so the face can open
again straight away; on anything unexpected it falls back to the PowerShell way and returns False (keep the pause).
"""
from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterable

from . import launcher

log = logging.getLogger(__name__)

EXIT_WAIT = 1.0  # seconds to wait for the stopped windows to exit


def _pattern(face_too: bool, screen: int | None) -> re.Pattern[str]:
    base = re.escape(launcher.COMMAND)
    if screen is not None:
        return re.compile(base + rf".*--side --screen {int(screen)}(\D|$)")  # screen 1, never 10 to 19
    return re.compile(base if face_too else base + ".*--side")


def own_windows(procs: Iterable, face_too: bool = True, screen: int | None = None) -> list:
    """The processes in `procs` (psutil-like) that are ARVEX windows the PowerShell filter would stop."""
    pattern = _pattern(face_too, screen)
    found = []
    for proc in procs:
        try:
            name = (proc.name() or "").lower()
            if not name.startswith("python"):
                continue
            if pattern.search(" ".join(proc.cmdline() or [])):
                found.append(proc)
        except Exception:  # noqa: BLE001 - gone or not ours to read: not a window we can close
            continue
    return found


def stop_and_wait(windows: list, psutil_mod, wait: float = EXIT_WAIT) -> bool:
    """Stop `windows` and every process under them; True when all have exited within `wait` seconds."""
    victims = []
    for proc in windows:
        try:
            victims.extend(proc.children(recursive=True))  # WebView2 holds the profile, so it must go too
        except Exception:  # noqa: BLE001 - it exited already
            pass
        victims.append(proc)
    for proc in victims:
        try:
            proc.kill()
        except Exception:  # noqa: BLE001 - it exited already, or isn't ours
            pass
    _gone, alive = psutil_mod.wait_procs(victims, timeout=wait)
    return not alive


def close_windows_and_wait(face_too: bool = True, screen: int | None = None, psutil_mod=None) -> bool:
    """Close ARVEX's windows; True only when they are known to have exited (the face may open again at once)."""
    if sys.platform != "win32" and psutil_mod is None:
        return False
    try:
        if psutil_mod is None:
            import psutil as psutil_mod
        windows = own_windows(psutil_mod.process_iter(), face_too, screen)
        gone = stop_and_wait(windows, psutil_mod)
    except Exception as exc:  # noqa: BLE001 - the old way still closes them
        log.debug("Closing the windows in-process failed (%s); using PowerShell.", type(exc).__name__)
        launcher.close_screen_windows(face_too, screen)
        return False
    if not gone:
        log.info("A window was still exiting after %.1f s; waiting the usual pause.", EXIT_WAIT)
    return gone
