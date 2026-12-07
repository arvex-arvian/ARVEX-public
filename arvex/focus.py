"""Which window is in front, and whether ARVEX may type into it (#868).

`open_app` records the app it started here; `type_text` and `press_keys` ask `refusal()` before
sending anything. Pure code with no Windows calls, so every rule is tested on any OS. The front
window's exe path comes from the Windows adapters (`WinApps.front_exe`, `Focus.exe`).
"""

from __future__ import annotations

import ntpath
import os
import re
import time
from dataclasses import dataclass

from .apps import App
from .text import squash

RECENT_OPEN = 30.0  # seconds an "open X" still counts
FRONT_WAIT = 3.0  # seconds open_app waits for the window to come to the front
FRONT_POLL = 0.1

# exe name -> the names Dilshan says for it. Typing into these needs the app named in the request.
CHAT_APPS: dict[str, tuple[str, ...]] = {
    "claude.exe": ("claude",),
    "chatgpt.exe": ("chatgpt", "chat gpt"),
    "whatsapp.exe": ("whatsapp",),
    "whatsapp.root.exe": ("whatsapp",),
    "ms-teams.exe": ("teams",),
    "teams.exe": ("teams",),
    "slack.exe": ("slack",),
    "discord.exe": ("discord",),
    "telegram.exe": ("telegram",),
    "messenger.exe": ("messenger",),
    "signal.exe": ("signal",),
    "skype.exe": ("skype",),
    "viber.exe": ("viber",),
    "element.exe": ("element",),
}

_SHOWN = {"whatsapp": "WhatsApp", "chatgpt": "ChatGPT"}  # how a spoken name is written; others are title-cased

UNKNOWN ="I can't tell which window is in front, so I didn't type that."

# Folders that hold many programs: never treated as one app's own folder.
_SHARED_FOLDERS = frozenset({"c:\\windows", "c:\\windows\\system32", "c:\\program files", "c:\\program files (x86)"})


@dataclass(frozen=True)
class Opened:
    name: str
    app: App
    at: float  # time.monotonic()


class RecentOpen:
    """The app ARVEX opened last, for RECENT_OPEN seconds."""

    def __init__(self) -> None:
        self._opened: Opened | None = None

    def record(self, app: App, now: float | None = None) -> None:
        self._opened = Opened(app.name, app, time.monotonic() if now is None else now)

    def current(self, now: float | None = None) -> Opened | None:
        now = time.monotonic() if now is None else now
        if self._opened is not None and now - self._opened.at > RECENT_OPEN:
            self._opened = None
        return self._opened

    def clear(self) -> None:
        self._opened = None


recent = RecentOpen()  # what the skills use; tests pass their own


def _norm(path: str) -> str:
    return ntpath.normcase(ntpath.normpath(path)) if path else ""


def _is_launcher_folder(folder: str) -> bool:
    if not folder or folder in _SHARED_FOLDERS:
        return False
    return folder != _norm(os.environ.get("LOCALAPPDATA", ""))


def front_is(app: App, exe_path: str) -> bool:
    """Is the process at `exe_path` this app? Exe match, Store package folder, or its launcher folder."""
    front = _norm(exe_path)
    if not front:
        return False
    if app.exe:
        wanted = _norm(app.exe)
        if front == wanted:
            return True
        folder = ntpath.dirname(wanted)  # Discord/Teams/Slack: Update.exe starts app-x.y\Discord.exe
        if _is_launcher_folder(folder) and front.startswith(folder + "\\"):
            return True
    if app.install_dir:
        return front.startswith(_norm(app.install_dir) + "\\")
    return False


def _named(user_text: str, names: tuple[str, ...]) -> bool:
    said = squash(re.sub(r"[^\w\s]", " ", user_text))
    return any(re.search(rf"\b{re.escape(n)}\b", said) for n in names)


def refusal(front_exe: str, user_text: str, opened: Opened | None) -> str | None:
    """The spoken reason not to type or press keys now, or None to go ahead."""
    if not front_exe:
        return UNKNOWN
    names = CHAT_APPS.get(ntpath.basename(front_exe).lower())
    if names is not None and not _named(user_text, names):
        shown = _SHOWN.get(names[0], names[0].title())
        return f"{shown} is in front, and I don't type into chat apps unless you name them."
    if opened is not None and not front_is(opened.app, front_exe):
        return f"{opened.name} isn't in front, so I didn't type that."
    return None
