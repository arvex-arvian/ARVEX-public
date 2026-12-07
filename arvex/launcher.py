"""Open the face and the side screens in ARVEX's own app windows (arvex/appwindow.py, WebView2).

Each window is a process of its own, so ARVEX can close one again. They are full screen with no
frame, titled "ARVEX", with ARVEX's icon and sound allowed without a click.
"""

from __future__ import annotations

import importlib.util
import logging
import re
import subprocess
import sys
import threading

from .appwindow import EXIT_NO_WEBVIEW, WINDOW_SIZE
from .monitors import Monitor, window_spot

log = logging.getLogger(__name__)

MODULE = "arvex.appwindow"
COMMAND = f"-m {MODULE} "  # how a window's command line starts, so nothing that merely mentions it matches
SCREEN_TITLE = "ARVEX screen"  # each side window is "ARVEX screen <n>" (web/screen.js uses the same title)
FACE_TITLE = "ARVEX"
_PYTHON_EXES = {"python.exe", "pythonw.exe", "python", "pythonw"}


def is_own_window(exe: str, title: str) -> bool:
    """The face or a side screen: Python running a window titled "ARVEX" or "ARVEX screen <n>"."""
    name = re.split(r"[\\/]", exe or "")[-1].lower()
    return name in _PYTHON_EXES and (title == FACE_TITLE or title.startswith(SCREEN_TITLE + " "))


NOT_INSTALLED = ("ARVEX's window part (pywebview) isn't installed, so the face can't open. "
                 "Run scripts\\setup.bat again, then start ARVEX.")


def window_args(url: str, fullscreen: bool = True, position: tuple[int, int] | None = None,
                title: str = "ARVEX", screen: int | None = None) -> list[str]:
    """The command line for one app window. `screen` marks a side screen, so it can be closed by number."""
    args = [sys.executable, "-m", MODULE, "--url", url, "--title", title]
    if position is not None:
        args += ["--x", str(position[0]), "--y", str(position[1])]
    if not fullscreen:
        args.append("--windowed")
    if screen is not None:
        args += ["--side", "--screen", str(screen)]
    return args


_warned = False  # say it once, not once per screen


def webview_installed() -> bool:
    return importlib.util.find_spec("webview") is not None


def open_window(url: str, fullscreen: bool = True, position: tuple[int, int] | None = None,
                title: str = "ARVEX", screen: int | None = None) -> subprocess.Popen | None:
    """Open `url` in an ARVEX app window. None if it couldn't start."""
    global _warned
    if not webview_installed():
        if not _warned:
            log.error(NOT_INSTALLED)
            _warned = True
        return None
    try:
        # The window's own messages (like a missing WebView2) show in ARVEX's console.
        proc = subprocess.Popen(window_args(url, fullscreen, position, title, screen), stdout=subprocess.DEVNULL)
    except OSError as exc:
        log.warning("Couldn't open ARVEX's window (%s)", exc)
        return None
    threading.Thread(target=_log_if_it_cant_start, args=(proc, title), daemon=True).start()
    return proc


def _log_if_it_cant_start(proc: subprocess.Popen, title: str) -> None:
    """Put a window that dies at start-up (no WebView2, broken pywebview) in ARVEX's own log too."""
    if proc.wait() == EXIT_NO_WEBVIEW:
        log.error("ARVEX's window \"%s\" couldn't open. The console line above says why.", title)


def open_screen_window(url: str, monitor: Monitor, monitors: list[Monitor], profile_name: str):
    """A full-screen side window on `monitor`, in a process of its own so ARVEX can close it again."""
    return open_window(url, True, window_spot(monitor, monitors, WINDOW_SIZE),
                       f"{SCREEN_TITLE} {monitor.number}", int(profile_name))


def close_screen_windows(face_too: bool = False, screen: int | None = None) -> None:
    """Close every side screen's window (and the face's, if asked), including ones from an earlier run.

    `screen` closes just that screen's side window. Terminating our own Popen isn't enough: a window
    left open by an earlier run (after a crash) belongs to a process this run didn't start.
    """
    if sys.platform != "win32":
        return
    match = f"-like '*{COMMAND}*'" if face_too else f"-like '*{COMMAND}*--side*'"
    if screen is not None:
        match = f"-match '{re.escape(COMMAND)}.*--side --screen {int(screen)}(\\D|$)'"  # screen 1, never 10 to 19
    script = ("Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" | "
              f"Where-Object {{ $_.CommandLine {match} }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("Couldn't close the side screens: %s", exc)


def hide_screens_from_taskbar(wait_seconds: float = 12.0) -> None:
    """Keep the side screens off the taskbar, so only the face has a button there. Windows only.

    The windows take a few seconds to open, so this keeps looking until `wait_seconds` pass.
    """
    if sys.platform != "win32":
        return
    import ctypes
    import time
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gwl_exstyle, ws_ex_toolwindow, ws_ex_appwindow = -20, 0x80, 0x40000
    hidden: set[int] = set()

    def visit(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if length and user32.IsWindowVisible(hwnd) and hwnd not in hidden:
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            if re.fullmatch(rf"{SCREEN_TITLE} \d{{1,2}}", title.value):  # only ARVEX's own side screens
                style = user32.GetWindowLongW(hwnd, gwl_exstyle)
                # The taskbar only notices a new style when the window is hidden and shown again.
                user32.ShowWindow(hwnd, 0)
                user32.SetWindowLongW(hwnd, gwl_exstyle, (style | ws_ex_toolwindow) & ~ws_ex_appwindow)
                user32.ShowWindow(hwnd, 8)  # SW_SHOWNA: show it again without taking focus from the face
                hidden.add(hwnd)
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
    deadline = time.monotonic() + wait_seconds
    try:
        while time.monotonic() < deadline:
            user32.EnumWindows(callback, 0)
            time.sleep(0.5)
    except Exception as exc:  # runs in a daemon thread: log anything, never die silently
        log.debug("Couldn't keep the side screens off the taskbar: %s", exc)


def open_face(url: str, fullscreen: bool = True, position: tuple[int, int] | None = None) -> None:
    if open_window(url, fullscreen, position) is not None:
        log.info("Opened the face")
