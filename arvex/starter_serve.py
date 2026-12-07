"""Serving the starter, and handing its port to a new starter on new code (#1968).

The handover: stop listening (the port is free, this process still alive), start the new starter detached, and
wait up to HANDOVER_WAIT for a starter with another process id to hold the port. Then this one exits. If none
comes up, listen again and keep the old code: the phone never loses its starter because of broken new code.
The new starter binds as soon as the port is free; if this one listens again first, the new one finds a starter
on the port and leaves (arvex/starter_ports.py), so two never serve at once.

data/starter.json (pid, version, since) lets "check the phone starter" tell which code the running one has.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path

from aiohttp import web

from . import ports
from .config import PROJECT_ROOT
from .starter_app import BUSY
from .starter_ports import bind_failed
from .starter_restart import launched_recently, successor_command, watch

log = logging.getLogger("arvex.starter")

HANDOVER_WAIT = 20.0
LOOK_EVERY = 1.0
RECORD_FILE = PROJECT_ROOT / "data" / "starter.json"


def write_record(path: Path, version: str | None, now: Callable[[], datetime] = datetime.now) -> None:
    """Note this starter's process and code version; a failed write only costs the voice check its answer."""
    record = {"pid": os.getpid(), "version": version, "since": now().astimezone().isoformat(timespec="seconds")}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(record), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("Couldn't write %s (%s)", path.name, type(exc).__name__)


def spawn(command: list[str], env: dict[str, str] | None) -> None:
    """Start the new starter with no window, on its own, with the environment from before .env was read."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(command, cwd=PROJECT_ROOT, env=dict(os.environ) if env is None else dict(env),
                     creationflags=flags, close_fds=True)


class Handover:
    def __init__(self, runner: web.AppRunner, site: web.TCPSite, port: int, env: dict[str, str] | None = None, *,
                 start: Callable[[list[str], dict[str, str] | None], None] = spawn,
                 holder: Callable[[int], ports.Holder | None] = ports.holder,
                 wait: float = HANDOVER_WAIT, look_every: float = LOOK_EVERY,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.runner, self.site, self.port, self.env = runner, site, port, env
        self.start, self.holder, self.wait, self.look_every, self.sleep = start, holder, wait, look_every, sleep

    async def __call__(self, old: str | None, new: str) -> bool:
        """True once a new starter holds the port (this one should exit), False after a rollback."""
        log.info("starter code changed (%s → %s), restarting", old, new)
        await self.site.stop()
        try:
            await asyncio.to_thread(self.start, successor_command(), self.env)
        except OSError as exc:
            log.error("Couldn't start the new starter (%s)", type(exc).__name__)
        else:
            if await self._taken_over():
                return True
        return await self._listen_again(old)

    async def _taken_over(self) -> bool:
        for _ in range(max(1, int(self.wait / self.look_every))):
            await self.sleep(self.look_every)
            if await self._new_starter_holds_port():
                return True
        return False

    async def _new_starter_holds_port(self) -> bool:
        held = await asyncio.to_thread(self.holder, self.port)
        if held is not None and held.kind == ports.STARTER:  # this process is SELF; STARTER is another one
            log.info("handed over to process %d", held.pid)
            return True
        return False

    async def _listen_again(self, old: str | None) -> bool:
        site = web.TCPSite(self.runner, "127.0.0.1", self.port)
        try:
            await site.start()
        except OSError as exc:  # taken just now: by the new starter after all, or by something else
            if not await self._new_starter_holds_port():
                log.error("The starter lost port %d (%s) and closes.", self.port, type(exc).__name__)
            return True
        self.site = site
        log.warning("new starter didn't come up; keeping %s", old)
        return False


async def serve(app: web.Application, port: int, version: str | None, env: dict[str, str] | None = None,
                record: Path | None = None) -> int:
    """Listen on 127.0.0.1 until a new starter takes over (0), or the bind fails (bind_failed's code)."""
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", port)
        try:
            await site.start()
        except OSError as exc:
            return bind_failed(port, exc)
        log.info("ARVEX starter listening on 127.0.0.1:%d (code %s)", port, version or "unknown")
        await asyncio.to_thread(write_record, record or RECORD_FILE, version)
        app_busy = app.get(BUSY, lambda: False)  # a phone start in progress
        await watch(version, Handover(runner, site, port, env), lambda: app_busy() or launched_recently())
        return 0
    finally:
        await runner.cleanup()


def run(app: web.Application, port: int, version: str | None, env: dict[str, str] | None = None) -> int:
    return asyncio.run(serve(app, port, version, env))
