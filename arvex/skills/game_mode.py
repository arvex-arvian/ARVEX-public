"""Offline "game mode" (#1944): "ARVEX, game mode" (or "PS5 mode") blacks out this PC's screens except the middle
one and starts the desk to Dilshan's game height (M2) at the same moment; "game mode off" brings the screens back.

The phrases, the screen to keep and the preset live in `config/modes/game.json` (`arvex/modes.py`). The skill
matches the whole phrase locally, so it works with the network off and never reaches the router or Claude. The
screens to black out come from the room show's route file (`black_rects`): on DILSHAN TOP, ACER and DLAP, on PRIVATE
LAP and LEN, as windows from a warm helper child (`BlackScreens`). The desk moves only on the PC with the bridge
(`ModeDesk`). While game mode is on, the room show plays lights only: no sand and no desk.

Game mode lives in memory only, so it is off after a restart. A stop stops the desk but leaves the screens black;
only "game mode off" ("normal screens"), the stop file `data/game.stop` (#1922, `StopFile`) or closing ARVEX ends it.

With `both_pcs` and the room show's link, the hearing PC tells the other laptop (`ModePeer`, #1944 part 2), which
plays it silently and never sends it back; only the desk owner taps. If both mics heard it, only the first PC speaks.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

from ..modes import MODES_DIR, Mode, load_mode
from ..monitors import list_monitors
from . import Skill, SkillContext, env_str, strip_fillers
from ._desk_words import desk_stop_words
from ._mode_desk import ModeDesk
from ._mode_peer import ModePeer, NoPeer, mode_peer
from ._mode_room import quiet_room_show
from ._mode_screens import BlackScreens, black_rects
from ._mode_stopfile import StopFile
from ._sand_route import HOSTS, ROUTE_FILE, load_route
from .desk import STOPPED, UNREACHABLE

log = logging.getLogger("arvex.game_mode")

CANT_MATCH = "I can't match your screens."
SCREENS_FAILED = "I couldn't black out the screens."
AT_THE_PC = "I only start game mode when you ask me at the PC."
_MAX_WORDS = 6


class GameModeSkill(Skill):
    name = "game_mode"
    order = 35  # before the desk (40), so "game mode" is never read as a desk or lights command
    needs_speaker = True  # the desk part follows the voice lock, as "desk preset 2" does

    def __init__(self, mode_file: Path | None = None, screens: BlackScreens | None = None, monitors=list_monitors,
                 route_file: Path = ROUTE_FILE, desk: ModeDesk | None = None,
                 stop_file: StopFile | None = None) -> None:
        self.mode_file = mode_file or MODES_DIR / "game.json"
        self.mode: Mode | None = None
        self.screens, self.desk, self._monitors, self._route_file = screens, desk, monitors, route_file
        self.stop_file = stop_file or StopFile()  # data/game.stop ends game mode; only watched while it is on
        self.cfg: dict | None = None
        self.host = ""
        self.peer: ModePeer | NoPeer = NoPeer()
        self._ctx = SkillContext()
        self._on = False
        self._lock = asyncio.Lock()
        self._jobs: set[asyncio.Task] = set()

    def setup(self, ctx: SkillContext) -> bool:
        self.mode = load_mode(self.mode_file)
        if self.mode is None:
            return False  # load_mode said why
        self._ctx = ctx
        self.cfg = load_route(self._route_file)
        host = env_str("ARVEX_SHOW_HOST", "").strip().lower()
        self.host = host if host in HOSTS else ""
        self.screens = self.screens or BlackScreens()
        self.desk = self.desk or ModeDesk(ctx)
        if env_str("ARVEX_DESK_URL", "") and env_str("ARVEX_SHOW_ROLE", "").strip().lower() == "follower":
            log.warning("Game mode: ARVEX_DESK_URL is set on the follower too; only the desk's own PC should tap it")
        if self.screens.available:
            self._soon(self.screens.warm(), "warm")
        self.peer = mode_peer(self.mode, os.environ, self._from_peer, self.desk.halt)
        self._soon(self.peer.keep_open(), "link")  # listen for the other laptop from the start
        return True

    def active(self) -> bool:
        return self._on

    def match(self, text: str) -> str | None:
        t = strip_fillers(text, ("now", "turn on"))
        if self.mode is None or not t or len(t.split()) > _MAX_WORDS:
            return None
        return self.mode.match(t)

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "on" and getattr(ctx.speaker, "trigger", "") == "remote":
            return AT_THE_PC  # nobody may be at the desk to see it move
        async with self._lock:
            on = request == "on"
            echo = self.peer.from_peer_lately(on)  # both mics heard it: the other PC sent it, and it speaks
            if not echo:  # "off" goes too when off here, so the other PC never stays black
                self.peer.send_set(on, on and not self._on and bool(self.mode.desk_on)
                                   and self.desk.voice_allows(ctx.speaker))
            said = (await self._start(ctx.speaker))[0] if on else await self._end()
            return "" if echo and said in (self.mode.say_on, self.mode.say_off, self.mode.say_already_off) else said

    async def _from_peer(self, on: bool, desk: bool) -> int:
        """The other laptop heard it: play it here, silently, and never send it back. How many screens are black."""
        async with self._lock:
            if on:
                return (await self._start(None, peer_desk=desk))[1]
            if self._on:
                await self._end()
            return 0

    async def _start(self, speaker: object, peer_desk: bool | None = None) -> tuple[str, int]:
        mode = self.mode
        began = time.perf_counter()
        again = self._on
        if not again:
            self._on = True
            if mode.desk_on and peer_desk is not False:  # its own task: the screens never wait for it
                self.desk.start(mode.desk_on, speaker, began, voice_checked=peer_desk is True)
            sand = quiet_room_show(getattr(self._ctx.assistant, "skills", None) or (), self.active)
            if sand is not None:
                self._soon(sand, "sand")  # the sand ends in parallel
        # Already on: no tap, but the screens go up again (Esc twice or a new helper may have taken them down).
        mons = await asyncio.to_thread(self._monitors)
        rects = black_rects(self.cfg, self.host, mons, mode.keep_screens)
        shown = await self.screens.show(list(rects.values())) if rects else 0
        if shown:
            log.info("Game mode: %d of %d screens black (%s) %d ms after the command", shown, len(rects),
                     ", ".join(rects), (time.perf_counter() - began) * 1000)
            await self.stop_file.arm(self._stop_by_file)
            return mode.say_on, shown
        self._on = False  # nothing is black, so game mode is off and the next "game mode" tries again
        self.stop_file.disarm()
        if again:
            await self.screens.hide()  # no window from before stays up while game mode is off
        if not rects:
            log.info("Game mode: none of this PC's monitors is a listed screen, so nothing goes black")
            return CANT_MATCH, 0
        self._rewarm()
        return SCREENS_FAILED, 0

    async def _end(self) -> str:
        if not self._on:
            return self.mode.say_already_off
        self._on = False
        self.stop_file.disarm()
        if not await self.screens.hide():
            log.warning("Game mode: the helper didn't answer, so it was ended (its windows close with it)")
            self._rewarm()
        return self.mode.say_off

    async def _stop_by_file(self) -> None:
        """The stop file: the same as "game mode off"."""
        async with self._lock:
            if self._on:
                await self._end()

    def _rewarm(self) -> None:
        """A new helper now, so the next "game mode" doesn't wait for a cold one."""
        if self.screens.available:
            self._soon(self.screens.warm(), "warm")

    async def stop_now(self, text: str | None) -> str | None:
        """Stop game mode's desk move (the screens stay black). None when it wasn't moving or `text` isn't a stop."""
        if self.desk is None or (text is not None and desk_stop_words(text) is None):
            return None
        stopped = await self.desk.halt()
        if stopped is None and not self.desk.owner():
            stopped = await self.peer.send_stop()  # the desk is on the other laptop's bridge
        if stopped is None:
            return None
        return STOPPED if stopped else UNREACHABLE

    async def close(self) -> None:
        self._on = False
        self.stop_file.disarm()
        await self.peer.close()
        for job in list(self._jobs):
            job.cancel()
        if self.desk is not None:
            await self.desk.close()
        if self.screens is not None:
            await self.screens.close()

    def _soon(self, coro: Any, what: str) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro, name=f"arvex-game-mode-{what}")
        except RuntimeError:
            coro.close()  # set up outside the loop (a test): the helper starts on the first "game mode"
            return
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)
        task.add_done_callback(_log_failure)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Game mode: a background step failed (%s)", type(task.exception()).__name__)
