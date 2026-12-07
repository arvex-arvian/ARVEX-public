"""Open and close apps by voice: "open Chrome", "close Spotify".

Only apps in the list built from the Start Menu and the Store are ever started or closed, never
text the user said. Open is a SAFE tool. Close is a CONFIRM tool and asks the app to quit politely;
nothing is force-killed. The voice command and the Claude tools share the same code and the same
gate (`ToolPolicy.authorize`), so a switched-off tool stays off on both paths.

The tools are in `apps_tools.py`, the voice command's match, run and gate in `apps_voice.py` (#1750).
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
from pathlib import Path

from .. import focus
from ..apps import (
    PROTECTED_EXES,
    App,
    AppCatalog,
    Match,
    RealWinApps,
    WinApps,
    default_folders,
    exe_name,
    parse_aliases,
)
from ..focus import FRONT_POLL, FRONT_WAIT, RecentOpen, front_is
from ..intent import Target
from ..tools import Tool
from . import Skill, SkillContext, env_str
from .apps_tools import NOT_FOUND, CloseAppTool, OpenAppTool  # noqa: F401 - moved there (#1750), re-exported
from .apps_voice import PICK_WINDOW, AppsVoice  # noqa: F401 - moved there (#1750), re-exported

log = logging.getLogger(__name__)

REFRESH_TIMEOUT = 5.0  # seconds to wait for a fresh list when a name is not found
CLOSE_WAIT = 3.0  # seconds to wait and see that the app went
FRONT_ASK = 0.5  # seconds after the start before the first "bring it forward"

LISTING = "Give me a second, I'm still listing your apps."

shared: Apps | None = None  # the running list, for the windows skill (#69)


class Apps:
    """The list plus the two actions, shared by the voice command and the tools."""

    def __init__(self, catalog: AppCatalog, recent: RecentOpen | None = None, front_wait: float = FRONT_WAIT) -> None:
        self.catalog = catalog
        self.win = catalog.win
        self.recent = recent if recent is not None else focus.recent
        self.front_wait = front_wait

    async def locate(self, spoken: str) -> Match:
        match = self.catalog.find(spoken)
        if match.kind != "none":
            return match
        try:
            await asyncio.wait_for(asyncio.to_thread(self.catalog.refresh), REFRESH_TIMEOUT)
        except (asyncio.TimeoutError, Exception):
            log.warning("App list refresh did not finish")
        return self.catalog.find(spoken)

    @staticmethod
    def ask_which(match: Match) -> str:
        a, b = match.apps
        return f"{a.name} or {b.name}?"

    async def open(self, app: App) -> str:
        try:
            await asyncio.to_thread(self.win.start, app)
        except Exception:
            log.exception("Could not open an app")
            return f"I couldn't open {app.name}."
        self.recent.record(app)  # even if the window never comes up: typing is then refused, not misdirected
        if await self._wait_for_front(app):
            return f"Opening {app.name}."
        return f"{app.name} opened but isn't in front."

    async def _wait_for_front(self, app: App) -> bool:
        """Wait up to `front_wait` seconds for the app's window to be in front, asking Windows twice."""
        waited, asked = 0.0, False
        while True:
            try:
                if front_is(app, await asyncio.to_thread(self.win.front_exe)):
                    return True
                if not asked and waited >= FRONT_ASK:
                    asked = True
                    await asyncio.to_thread(self.win.bring_forward, app)
            except Exception:
                log.exception("Could not check the front window")
                return False
            if waited >= self.front_wait:
                break
            await asyncio.sleep(FRONT_POLL)
            waited += FRONT_POLL
        try:
            await asyncio.to_thread(self.win.bring_forward, app)
            return front_is(app, await asyncio.to_thread(self.win.front_exe))
        except Exception:
            log.exception("Could not bring an app forward")
            return False

    async def close(self, app: App, cancelled: asyncio.Event | None = None) -> str:
        if app.exe and exe_name(app.exe) in PROTECTED_EXES:
            return f"I won't close {app.name}."
        if not self.catalog.ready.is_set():
            return LISTING
        pids = await asyncio.to_thread(self.win.running, app)
        if not pids:
            return f"{app.name} isn't running."
        if cancelled is not None and cancelled.is_set():  # a thread can't be stopped: check before acting
            return "Stopped."
        sent = await asyncio.to_thread(self.win.ask_to_close, pids)
        if not sent:
            return f"{app.name} has no window to ask, so it's still open."
        deadline = time.monotonic() + CLOSE_WAIT
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            if not await asyncio.to_thread(self.win.running, app):
                return f"Closed {app.name}."
        return f"{app.name} is still open. It may be asking to save, or hiding in the tray."


class AppsSkill(AppsVoice, Skill):
    name = "apps"
    # Only "open": an app that isn't on the list makes `match()` refuse the phrase, so the brain answers instead.
    targets = (
        Target("open_app", "Open an app installed on this PC by its name.",
               ("open {app}", "launch {app}", "fire up {app}", "bring up {app}", "open up {app}",
                "get {app} open", "open the {app} app", "pull up {app}"),
               args={"type": "object", "properties": {"app": {"type": "string", "description": "The app's name"}},
                     "required": ["app"]},
               phrase="open {app}"),
    )

    def __init__(self, win: WinApps | None = None, folders: list[Path] | None = None) -> None:
        self.win = win
        self.folders = folders
        self.apps: Apps | None = None
        self._pending: tuple[str, list[App], float] | None = None  # the question ARVEX asked last

    def setup(self, ctx: SkillContext) -> bool:
        if self.win is None:
            if sys.platform != "win32":
                log.info("Apps skill needs Windows")
                return False
            self.win = RealWinApps(env_str("ARVEX_CHROME_PROFILE", "").strip())
        aliases = parse_aliases(env_str("ARVEX_APP_ALIASES", ""))
        catalog = AppCatalog(self.folders if self.folders is not None else default_folders(), self.win, aliases)
        catalog.scan_folders()  # names only, quick: open works at once
        self.apps = Apps(catalog)
        global shared
        shared = self.apps
        threading.Thread(target=self._full_refresh, args=(catalog,), name="app-list", daemon=True).start()
        return True

    @staticmethod
    def _full_refresh(catalog: AppCatalog) -> None:
        try:
            catalog.refresh()
        except Exception:
            log.exception("Could not build the app list")

    def tools(self) -> list[Tool]:
        return [OpenAppTool(self.apps), CloseAppTool(self.apps)] if self.apps else []
