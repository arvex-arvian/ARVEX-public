"""Game mode's screens (#1944): which of this PC's screens go black, and `BlackScreens`, ARVEX's side of the warm
helper child (`python -m arvex.skills._black_main`).

Which screens: the room show's route file (`config/room-show/screens.json`) and its matcher (`pick_host`,
`local_screens`), minus the mode's `keep_screens`. A live monitor that matches no listed screen never gets a
window, and when nothing matches nothing goes black.

The child starts warm with ARVEX (`warm`), so showing is one stdin line; each command waits at most
`REPLY_TIMEOUT` for its answer. A child starting cold gets `READY_TIMEOUT` to say it is ready (Python, tkinter
and `Tk()`), so a slow start never counts against a command. A dead child is started again once. `close()` closes
its stdin, so it closes its windows and ends; it is killed if it doesn't. The child never gets ARVEX's keys or tokens.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from ..config import PROJECT_ROOT
from ._sand_route import MonitorLike, Rect, local_screens, pick_host

log = logging.getLogger("arvex.game_mode")

CHILD = "arvex.skills._black_main"
REPLY_TIMEOUT = 1.0  # the hard limit for the screens to go black (#1944)
READY_TIMEOUT = 10.0  # a cold child: Python, tkinter and the first `Tk()`
KILL_AFTER = 0.5
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000  # as the sand child: never slows the mic or the speech-to-text
_SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD")

Spawn = Callable[[list[str]], Awaitable[Any]]


def black_rects(cfg: dict | None, host: str, monitors: Iterable[MonitorLike], keep: Iterable[str]) -> dict[str, Rect]:
    """The screens of this PC that go black, by id; empty when the layout matches none of the route's screens."""
    if cfg is None:
        return {}
    mons = list(monitors)
    host = host or pick_host(cfg, mons) or ""
    kept = set(keep)
    return {sid: r for sid, r in local_screens(cfg, host, mons).items() if sid not in kept} if host else {}


class BlackScreens:
    def __init__(self, spawn: Spawn | None = None, windows: bool | None = None) -> None:
        self._spawn = spawn or _spawn_child
        self._proc: Any = None
        self._lock = asyncio.Lock()
        self._seq = 0
        on_windows = sys.platform == "win32" if windows is None else windows
        self.available = on_windows and (spawn is not None or importlib.util.find_spec("tkinter") is not None)

    async def warm(self) -> None:
        """Start the child now, so the first "game mode" doesn't wait for it."""
        async with self._lock:
            await self._ensure()

    async def show(self, rects: list[Rect], fade_ms: int = 0) -> int:
        """Black windows on `rects` and nowhere else; how many are up (0 when the child failed). `fade_ms`: slowly."""
        async with self._lock:
            reply = await self._ask({"op": "show", "rects": [list(r) for r in rects],
                                     **({"fade_ms": fade_ms} if fade_ms else {})})
            n = reply.get("n", 0) if reply else 0
            return n if isinstance(n, int) else 0

    async def hide(self) -> bool:
        """Every window down. False when the child didn't answer: it is then ended, which closes its windows."""
        async with self._lock:
            if self._proc is None or self._proc.returncode is not None:
                return True  # no child, no windows
            if await self._ask({"op": "hide"}, restart=False):
                return True
            await self._end()
            return False

    async def close(self) -> None:
        async with self._lock:
            await self._end()

    async def _ask(self, cmd: dict, restart: bool = True) -> dict | None:
        self._seq += 1
        cmd = {**cmd, "id": self._seq}
        for _ in range(2 if restart else 1):
            if restart and not await self._ensure():
                return None
            try:
                return await asyncio.wait_for(self._round_trip(cmd), REPLY_TIMEOUT)
            except asyncio.TimeoutError:  # first: on 3.11+ it is an OSError too
                log.warning("Game mode: the black-screen helper didn't answer in time")
                await self._end()
                return None
            except (OSError, AttributeError, EOFError) as exc:  # the child died: start a new one, once
                log.warning("Game mode: the black-screen helper is gone (%s)", type(exc).__name__)
                await self._end()
        return None

    async def _round_trip(self, cmd: dict) -> dict:
        self._proc.stdin.write((json.dumps(cmd) + "\n").encode())
        await self._proc.stdin.drain()
        want = cmd["id"]
        while True:
            raw = await self._proc.stdout.readline()
            if not raw:
                raise EOFError("the helper ended")
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                log.debug("Game mode: the helper said %s", raw[:200])
                continue
            if isinstance(msg, dict) and msg.get("id") == want:
                if "error" in msg:
                    log.warning("Game mode: the helper couldn't do it (%s)", str(msg["error"])[:40])
                return msg
            if isinstance(msg, dict) and msg.get("ok") == "esc":
                log.info("Game mode: Esc twice hid the black screens")

    async def _ensure(self) -> bool:
        if self._proc is not None and self._proc.returncode is None:
            return True
        if not self.available:
            return False
        started = time.perf_counter()
        try:
            self._proc = await self._spawn([sys.executable, "-m", CHILD])
        except OSError as exc:
            log.warning("Game mode: couldn't start the black-screen helper (%s)", type(exc).__name__)
            return False
        try:
            await asyncio.wait_for(self._ready(), READY_TIMEOUT)
        except (asyncio.TimeoutError, OSError, AttributeError, EOFError) as exc:
            log.warning("Game mode: the black-screen helper didn't get ready (%s)", type(exc).__name__)
            await self._end()
            return False
        log.info("Game mode: black-screen helper started (%d ms)", (time.perf_counter() - started) * 1000)
        return True

    async def _ready(self) -> None:
        while True:
            raw = await self._proc.stdout.readline()
            if not raw:
                raise EOFError("the helper ended")
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                msg = None
            if isinstance(msg, dict) and msg.get("ok") == "ready":
                return
            log.debug("Game mode: the helper said %s", raw[:200])

    async def _end(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(Exception):
            proc.stdin.close()  # the child closes its windows and ends when its stdin closes
        try:
            await asyncio.wait_for(proc.wait(), KILL_AFTER)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()


async def _spawn_child(argv: list[str]) -> Any:
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0) | BELOW_NORMAL_PRIORITY_CLASS} \
        if sys.platform == "win32" else {}
    env = {k: v for k, v in os.environ.items() if not any(w in k.upper() for w in _SECRET_WORDS)}
    return await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                cwd=str(PROJECT_ROOT), env=env, **flags)
