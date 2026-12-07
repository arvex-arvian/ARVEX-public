"""The app list and forgiving name matching. Pure apart from the Windows calls behind `WinApps`.
Moved from apps.py (#1729).
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

log = logging.getLogger("arvex.apps")  # one logger name for the apps, as before

MATCH_MIN = 0.7  # below this a name is not a match
TIE_MARGIN = 0.08  # a runner-up this close to the best one makes ARVEX ask which

_SKIP_NAMES = re.compile(r"\b(?:uninstall\w*|readme|help|documentation|website|license|release notes)\b", re.I)
_FILLER = {"the", "a", "an", "app", "application", "program", "my", "please", "arvex", "arvix", "arvis"}


@dataclass(frozen=True)
class App:
    name: str  # "Google Chrome": the shortcut's name or the Store app's display name
    kind: str  # "shortcut" or "store"
    launch: str  # the .lnk path, or the AUMID "Pkg_xyz!App"
    exe: str | None = None  # a shortcut's resolved target
    install_dir: str | None = None  # a Store app's package folder


@dataclass
class Match:
    kind: str  # "one", "tie" or "none"
    apps: list[App]


class WinApps(Protocol):
    """The only Windows-specific surface."""

    def resolve_shortcuts(self, paths: list[Path]) -> dict[Path, str]: ...  # .lnk -> target

    def store_apps(self) -> list[App]: ...

    def start(self, app: App) -> None: ...

    def running(self, app: App) -> list[int]: ...  # process ids, ARVEX's own browsers left out

    def front_exe(self) -> str: ...  # exe path of the front window's program; "" if unknown

    def bring_forward(self, app: App) -> bool: ...  # ask Windows to put the app's window in front

    def ask_to_close(self, pids: list[int]) -> int: ...  # polite request; how many windows got it


def default_folders() -> list[Path]:
    """The user's Start Menu first, so it wins a duplicate name, then the all-users one."""
    folders = []
    for var in ("APPDATA", "ProgramData"):
        base = os.environ.get(var)
        if base:
            folders.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return folders


def normalise(text: str) -> str:
    words = re.sub(r"[^\w\s]", " ", text.lower()).split()
    return " ".join(w for w in words if w not in _FILLER)


# Names people say for an app that its Start Menu name doesn't sound like. ARVEX_APP_ALIASES wins over these.
DEFAULT_ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code"}


def parse_aliases(raw: str) -> dict[str, str]:
    """`word=App name, other=App name` -> {normalised word: normalised App name}."""
    aliases = {}
    for item in raw.split(","):
        spoken, sep, target = item.partition("=")
        if sep and normalise(spoken) and normalise(target):
            aliases[normalise(spoken)] = normalise(target)
    return aliases


def _score(spoken: str, name: str) -> float:
    if spoken == name:
        return 1.0
    whole = difflib.SequenceMatcher(None, spoken, name).ratio()
    spoken_words, name_words = spoken.split(), name.split()
    best = [max((difflib.SequenceMatcher(None, w, n).ratio() for n in name_words), default=0.0) for w in spoken_words]
    if best and min(best) >= 0.8:  # every spoken word is (nearly) a word of the name
        coverage = min(len(spoken_words) / len(name_words), 1.0)
        return max(whole, sum(best) / len(best) * (0.9 + 0.1 * coverage))
    return whole


class AppCatalog:
    def __init__(self, folders: list[Path], win: WinApps, aliases: dict[str, str] | None = None) -> None:
        self.folders = folders
        self.win = win
        self._own_aliases = set(aliases or {})  # ARVEX_APP_ALIASES: always used, even when the app isn't found
        self.aliases = {**DEFAULT_ALIASES, **(aliases or {})}
        self._apps: list[App] = []
        self._lock = threading.Lock()
        self.ready = threading.Event()  # set once a full refresh (targets and Store apps) finished

    @property
    def apps(self) -> list[App]:
        return list(self._apps)

    def scan_folders(self) -> None:
        """Names only, from the Start Menu folders: fast, no PowerShell. Keeps what is already known."""
        found = self._scan()
        with self._lock:
            known = {a.launch: a for a in self._apps}
            self._apps = [known.get(a.launch, a) for a in found] + [a for a in self._apps if a.kind == "store"]

    def refresh(self) -> None:
        """Rebuild the whole list. Blocking: call it with asyncio.to_thread and a time limit."""
        found = self._scan()
        targets: dict[Path, str] = {}
        try:
            targets = self.win.resolve_shortcuts([Path(a.launch) for a in found])
        except Exception:
            log.exception("Could not read shortcut targets")
        apps: list[App] = []
        for app in found:
            target = targets.get(Path(app.launch))
            if target is None or not target.lower().endswith(".exe"):
                continue  # a broken shortcut, or one for a file or a web page
            apps.append(replace(app, exe=target))
        try:
            apps += self.win.store_apps()
        except Exception:
            log.exception("Could not list Store apps")
        with self._lock:
            self._apps = self._dedupe(apps)
        self.ready.set()
        log.info("App list refreshed: %d apps", len(self._apps))

    def _scan(self) -> list[App]:
        apps: list[App] = []
        for folder in self.folders:
            try:
                paths = sorted(folder.rglob("*.lnk"))
            except OSError:
                continue
            for path in paths:
                if _SKIP_NAMES.search(path.stem) or not normalise(path.stem):
                    continue
                apps.append(App(name=path.stem, kind="shortcut", launch=str(path)))
        return self._dedupe(apps)

    @staticmethod
    def _dedupe(apps: list[App]) -> list[App]:
        seen: set[str] = set()
        out = []
        for app in apps:  # the user's folder came first, so it wins
            key = normalise(app.name)
            if key and key not in seen:
                seen.add(key)
                out.append(app)
        return out

    def find(self, spoken: str) -> Match:
        """Pure, no I/O. One clear winner, a near tie (two to choose from), or nothing."""
        want = normalise(spoken)
        aliased = self.aliases.get(want)
        if aliased:
            found = self._find(aliased)
            if found.kind != "none" or want in self._own_aliases:
                return found
        return self._find(want)

    def _find(self, want: str) -> Match:
        if not want:
            return Match("none", [])
        scored = sorted(((_score(want, normalise(a.name)), a) for a in self._apps), key=lambda s: -s[0])
        scored = [s for s in scored if s[0] >= MATCH_MIN]
        if not scored:
            return Match("none", [])
        if scored[0][0] == 1.0 or len(scored) == 1 or scored[0][0] - scored[1][0] > TIE_MARGIN:
            return Match("one", [scored[0][1]])
        return Match("tie", [scored[0][1], scored[1][1]])
