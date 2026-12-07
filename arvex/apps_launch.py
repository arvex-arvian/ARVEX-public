"""Command lines for starting apps and Chrome, and which processes belong to an app. Pure, so tested on any OS.
Moved from apps.py (#1729).
"""

from __future__ import annotations

import ntpath
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from urllib.parse import urlsplit

from .apps_catalog import App

_PROFILE = re.compile(r"(?!\.+$)[A-Za-z0-9 _.][A-Za-z0-9 _.-]{0,63}")  # a Chrome profile folder name, not "." or ".."
# Programs that are never closed, whatever the list says.
PROTECTED_EXES = frozenset({
    "explorer.exe", "svchost.exe", "csrss.exe", "winlogon.exe", "wininit.exe", "lsass.exe", "services.exe",
    "smss.exe", "system", "dwm.exe", "taskmgr.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe",
    "windowsterminal.exe", "python.exe", "pythonw.exe", "py.exe", "regedit.exe", "mmc.exe",
})


def exe_name(path: str) -> str:
    """The lower-case file name of a Windows path, whatever OS the code runs on."""
    return ntpath.basename(path).lower()


def launch_args(app: App, chrome_profile: str) -> list[str] | None:
    """The command line that starts Chrome in a profile; None means start the app the usual way."""
    if not app.exe or exe_name(app.exe) != "chrome.exe" or not chrome_profile:
        return None
    if not _PROFILE.fullmatch(chrome_profile):
        return None
    return [app.exe, f"--profile-directory={chrome_profile}"]


def chrome_window_args(exe: str, box: tuple[int, int, int, int], url: str | Sequence[str],
                       chrome_profile: str = "") -> list[str]:
    """The command line for a new Chrome window that fills one screen (`monitors.window_box`) and opens `url`.

    `url` is one address, or a list of them for one window with a tab each, in order. A normal window,
    never full screen or kiosk, so the address bar stays in sight. Only https addresses are accepted
    (one bad address refuses them all), so nothing can sneak in as an extra Chrome flag.
    """
    urls = [url] if isinstance(url, str) else list(url)
    if not urls:
        raise ValueError("no address to open")
    for u in urls:
        parts = urlsplit(u)
        if parts.scheme != "https" or not parts.hostname or any(c.isspace() for c in u):
            raise ValueError("only https addresses open in a screen window")
    args = [exe]
    if chrome_profile and _PROFILE.fullmatch(chrome_profile):
        args.append(f"--profile-directory={chrome_profile}")
    x, y, width, height = box
    return args + ["--new-window", f"--window-position={x},{y}", f"--window-size={width},{height}",
                   "--start-maximized", *urls]


def chrome_tab_args(exe: str, url: str, chrome_profile: str) -> list[str]:
    """The command line that opens `url` in the named Chrome profile, never the last-used one.

    Raises ValueError when the profile is blank or not a folder name, or the address isn't plain https,
    so the caller can refuse instead of falling back to a profile it wasn't asked for.
    """
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or any(c.isspace() for c in url):
        raise ValueError("only https addresses open in a tab")
    if not chrome_profile or not _PROFILE.fullmatch(chrome_profile):
        raise ValueError("no valid Chrome profile")
    return [exe, f"--profile-directory={chrome_profile}", url]


def find_chrome(env: Mapping[str, str] | None = None) -> str | None:
    """chrome.exe from its usual install folders (all users, then this user), or None if it isn't there."""
    env = os.environ if env is None else env  # os.environ itself: on Windows its names ignore case
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = env.get(var)
        if base:
            path = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if path.is_file():
                return str(path)
    return None


def find_edge() -> Path | None:
    """msedge.exe, which comes with Windows, or None if it isn't there or this isn't Windows. Moved from shop/pdf.py
    (#1275)."""
    if os.name != "nt":
        return None
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(var)
        if base:
            exe = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if exe.is_file():
                return exe
    return None


def select_pids(processes: list[dict], app: App) -> list[int]:
    """Which of `processes` ({pid, path, cmd}) belong to `app`. Pure, so it is tested on any OS."""
    pids = []
    for proc in processes:
        path = str(proc.get("path") or "")
        cmd = str(proc.get("cmd") or "")
        if not path or exe_name(path) in PROTECTED_EXES:
            continue
        if "arvex" in cmd.lower():  # the face's own browser window
            continue
        if app.exe and ntpath.normcase(path) == ntpath.normcase(app.exe):
            pids.append(int(proc["pid"]))
        elif app.install_dir and ntpath.normcase(path).startswith(ntpath.normcase(app.install_dir) + "\\"):
            pids.append(int(proc["pid"]))
    return pids
