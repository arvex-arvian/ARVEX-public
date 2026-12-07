"""The room show's real screens (#1719 part C1): `SandScreens` plays the sand on this PC's route screens through
the overlay child (`python -m arvex.skills._sand_main`), so ARVEX's event loop, mic and windows never wait on the
drawing. On its own it plays solo, so `peer_check` opens no socket and says why; with the signed link the leader
wraps it (`JoinedScreens`, `_show_joined.py`) and the follower plays through it (`ShowFollower`, part C2).

`play()` reads which route screens this PC has, starts one child (killing any earlier one first) and returns at
once with the seconds until the sand reaches the face. `solo` False plays the joined timeline (`--joined`): the
whole route, so both laptops' sand lines up, each drawing only its own screens. `stop()` terminates the child
and kills it after 300 ms; a show cancelled while its child is starting kills that child as soon as it exists.
The child's `ready`/`done` lines go to the log. Nothing here sends anything to the lights or the desk.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import logging
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT
from ..monitors import list_monitors
from ._sand_route import HOSTS, ROUTE_FILE, MonitorLike, load_route, local_screens, pick_host, show_model
from ._sand_web import web_sweep
from ._show_link import PeerCheck, route_sha256
from ._show_ports import PEER_TIMEOUT, Which

log = logging.getLogger("arvex.room_show")

CHILD = "arvex.skills._sand_main"
KILL_AFTER = 0.3  # a child that hasn't gone this long after terminate is killed
NO_LINK = PeerCheck(False, "follower link not built yet", push=False)

Spawn = Callable[[list[str]], Awaitable[Any]]  # returns an asyncio.subprocess.Process (or a fake)
NO_FACE: tuple = ()  # #2213: `face_rect` when the overlay forms no face on this PC; never equals a screen's rect


class SandScreens:
    def __init__(self, route_file: Path = ROUTE_FILE, host: str = "", spawn: Spawn | None = None,
                 monitors: Callable[[], Sequence[MonitorLike]] = list_monitors, windows: bool | None = None,
                 clock: Callable[[], float] = time.time, web: Callable[[dict], None] | None = None) -> None:
        self.route_file = route_file
        self._web = web  # #1976: hand the sweep to ARVEX's own windows instead of starting the Tk overlay
        self.cfg = load_route(route_file)
        self.host = host if host in HOSTS else ""
        self._spawn = spawn or _spawn_child
        self._monitors, self._clock = monitors, clock
        self._proc: Any = None
        # #2213: the rect (x, y, w, h) the overlay forms the face on in the last play, NO_FACE when it forms none
        # here, None while not known (no play yet). The face cue (`_show_face_cue.py`) checks its sand against it.
        self.face_rect: tuple | None = None
        self._stops = 0  # a stop while play reads the monitors (before the lock) ends that play too
        self._lock = asyncio.Lock()  # one child at a time, also when two shows start close together
        why = _why_not(self.cfg, sys.platform == "win32" if windows is None else windows)
        self.available = not why
        if why:
            log.info("Room show: no sand on the screens (%s); the lights still play", why)
        else:
            log.info("Room show: sand route %s", route_sha256(self.cfg)[:12])

    async def peer_check(self, timeout: float = PEER_TIMEOUT) -> PeerCheck:
        return NO_LINK  # no socket until the signed link of part C2

    async def play(self, show: Which, start_in_ms: int, solo: bool) -> float:
        if not self.available or show not in ("wake", "sleep"):
            return 0.0
        stops = self._stops
        mons = list(await asyncio.to_thread(self._monitors))  # #2213: before the lock, so a stop never waits on it
        async with self._lock:
            await self._end_child()
            self.face_rect = None
            if self._stops != stops:
                log.info("Room show: stopped while the monitors were read, so no sand")
                return 0.0
            host = self.host or pick_host(self.cfg, mons)
            local = local_screens(self.cfg, host, mons) if host else {}
            if not local:
                log.info("Room show: none of this PC's monitors is a route screen, so no sand here "
                         "(ARVEX_SHOW_HOST, or the layout changed)")
                return 0.0
            model = show_model(self.cfg, show, local, joined=not solo)
            self.face_rect = local.get(model.face or "", NO_FACE)  # joined play: the wake's face screen
            start_at = round(self._clock() * 1000) + start_in_ms
            if self._web is not None:
                sweep = web_sweep(model, local, start_at)
                if sweep is not None:
                    self._web(sweep)
                log.info("Room show: %s sand on %s (%s, %s, ARVEX's own sand)", show, ", ".join(local), host,
                         "solo" if solo else "joined")
                return start_in_ms / 1000 + model.face_at if model.face_at else 0.0
            argv = [sys.executable, "-m", CHILD, "--show", show, "--start-at", str(start_at), "--host", host,
                    "--config", str(self.route_file), *([] if solo else ["--joined"])]
            self._proc = await self._start(argv)
            log.info("Room show: %s sand on %s (%s, %s)", show, ", ".join(local), host, "solo" if solo else "joined")
            return start_in_ms / 1000 + model.face_at if model.face_at else 0.0

    async def stop(self) -> None:
        self._stops += 1
        async with self._lock:
            await self._end_child()

    def busy(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def _start(self, argv: list[str]) -> Any:
        spawning = asyncio.ensure_future(self._spawn(argv))
        try:
            proc = await asyncio.shield(spawning)
        except asyncio.CancelledError:
            spawning.add_done_callback(_kill_late_child)  # a show stopped mid-start never leaves its child behind
            raise
        watch = asyncio.create_task(_watch(proc), name="arvex-room-show-sand")
        watch.add_done_callback(_log_failure)
        return proc

    async def _end_child(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(Exception):
            proc.stdin.close()  # the child also ends on its own when its stdin closes
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), KILL_AFTER)
        except ProcessLookupError:
            return
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(proc.wait(), 1.0)


def _why_not(cfg: dict | None, windows: bool) -> str:
    if cfg is None:
        return "no usable route file"
    if not windows:
        return "the overlay needs Windows"
    if not _has_tkinter():
        return "tkinter is not installed"
    return ""


def _has_tkinter() -> bool:
    return importlib.util.find_spec("tkinter") is not None


async def _spawn_child(argv: list[str]) -> Any:
    # Normal priority until its windows are up, then the child lowers itself (`below_normal`): started below
    # normal while ARVEX was starting, it came up after the first show was over and drew nothing (#1961).
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}
    env = {k: v for k, v in os.environ.items() if k != "ARVEX_SHOW_KEY"}  # the child draws; it never needs the key
    return await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                cwd=str(PROJECT_ROOT), env=env, **flags)


async def _watch(proc: Any) -> None:
    """Log the child's `ready` and `done` lines, anything else (a traceback) at debug only."""
    if proc.stdout is not None:
        async for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()[:200]
            if line.startswith(("ready", "done")):
                log.info("Room show: sand %s", line)
            elif line:
                log.debug("Room show: the sand child said %s", line)
    log.info("Room show: the sand child ended with code %s", await proc.wait())  # 0 is a clean end (#1961)


def _kill_late_child(spawning: asyncio.Future) -> None:
    if spawning.cancelled() or spawning.exception() is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        spawning.result().kill()


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Room show: reading the sand child failed (%s)", type(task.exception()).__name__)
