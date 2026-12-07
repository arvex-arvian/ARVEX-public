"""Start ARVEX from the iPhone app when it isn't running (issue #807).

The phone app's own server lives inside ARVEX, so when ARVEX is closed the phone can't reach it.
This is a tiny server that stays on all the time (`pythonw -m arvex.starter`, from a shortcut in
Windows' Startup folder, see scripts/install-starter.bat) and can do exactly one thing: open
scripts\\run.bat in a visible console window, and only when ARVEX isn't running already.

Like the phone server it listens on 127.0.0.1 only. The phone reaches it through
`tailscale serve --bg --set-path /starter http://127.0.0.1:8767`, so only Dilshan's own signed-in
devices can. Every request needs a paired phone's token, checked against data/phones.json each
time, so "forget my phones" locks the starter too. Nothing the phone sends reaches the command line.

With the autopilot on (ARVEX_AUTOPILOT=1), it also opens ARVEX again after a crash (#979, arvex/lifeguard.py).
Whether the autopilot is on or off, it sends one push when ARVEX has been down 5 minutes and Dilshan didn't
stop it himself (#1579).

It also owns the phone address `/` (#1579): `tailscale serve` sends `/` here and the phone app's other paths
(PHONE_PATHS) straight to ARVEX's phone server. While the phone server answers, `/` is its normal page, read
from disk; while it doesn't, `/` is a small "ARVEX is stopped" page (web/phone/stopped.html) instead of
Tailscale's Bad Gateway. Those pages are static and carry no data, so they need no token.

With ARVEX_KEEP_RUNNING=1 it opens ARVEX again after a closed window or a kill too, and starts it with no
console window, so there is no window to close by mistake (#1439).

`GET /api/status` (#930) tells the phone whether ARVEX is closed, starting or running, so the app can say
"ARVEX is starting…" instead of offering a Start button while ARVEX loads. It only reads: nothing starts.

Split into `starter_app.py` (the web app) and `starter_procs.py` (#1730); moved names are imported back here.
It logs every request and restarts itself on new code (#1968: starter_log.py, starter_restart.py, starter_serve.py).
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiohttp import web

from . import lifeguard, lifeline, starter_restart, starter_serve
from .codeversion import disk_version
from .config import PROJECT_ROOT, _env_bool, _env_int, _env_str, load_env_file
from .phone import DEFAULT_PHONE_PORT, warn_about_phone_host
from .starter_app import (  # noqa: F401
    PHONE_PATHS,
    REQUESTS_PER_MINUTE,
    START_GAP,
    STATUS_PER_MINUTE,
    STOPPED_FILES,
    IsRunning,
    IsStarting,
    Launch,
    _never_starting,
    _too_many,
    create_starter_app,
)
from .starter_ports import port_refused
from .starter_procs import (  # noqa: F401
    DEFAULT_FACE_PORT,
    DEFAULT_STARTER_PORT,
    PROBE_TIMEOUT,
    arvex_process_running,
    arvex_starting,
    clashing_port,
    hidden_command,
    is_arvex_command,
    port_open,
    run_bat_command,
)

log = logging.getLogger(__name__)

LOG_FILE = PROJECT_ROOT / "logs" / "starter.log"
CRASH_FILE = PROJECT_ROOT / "logs" / "crash.log"  # ARVEX's own crash report (arvex/lifeline.py)
STOP_WAIT = 2.0  # seconds the starter waits for the lifeguard to stop when it closes or hands over (#1968)

# The environment as Windows gave it to the starter, before .env was read into it (#929).
_windows_env: dict[str, str] | None = None


def load_starter_env(path: Path) -> None:
    """Read .env for the starter's own settings, and remember the environment from before.

    The starter keeps running for days, so what it read from .env must not reach the ARVEX it
    opens: config.load_env_file lets variables already set win, and ARVEX would keep old values.
    """
    global _windows_env
    _windows_env = dict(os.environ)
    load_env_file(path)


def launch_arvex(root: Path = PROJECT_ROOT) -> None:
    """Open run.bat in a console window of its own, so Dilshan can see ARVEX running and close it.
    With ARVEX_KEEP_RUNNING=1 there is no window to close (#1439); logs/arvex.log has what it would show.

    The phone's start and the autopilot restart both come through here. ARVEX gets the environment
    without the starter's .env values, so it reads the current .env itself.
    """
    hidden = _env_bool("ARVEX_KEEP_RUNNING", False)
    # Windows only; 0 elsewhere
    flags = getattr(subprocess, "CREATE_NO_WINDOW" if hidden else "CREATE_NEW_CONSOLE", 0)
    if _windows_env is None:
        log.debug("launch_arvex before load_starter_env: the child gets the live environment")
        env = dict(os.environ)
    else:
        env = dict(_windows_env)
    env["ARVEX_UNATTENDED_START"] = "1"  # the start-up show leaves the desk alone (#2001)
    command = hidden_command(root) if hidden else run_bat_command(root)
    starter_restart.note_launch()  # no self-restart while this ARVEX loads (#1968)
    subprocess.Popen(command, cwd=root, creationflags=flags, close_fds=True, env=env)


def add_watchers(app: web.Application, is_running: IsRunning, autopilot: bool, keep_running: bool = False) -> None:
    """For as long as the starter runs: the down-watch's push after 5 minutes down (#1579), always, and the
    restart check (#979, #1439) when the autopilot or keep-running is on. One loop and one ntfy channel for both."""
    from .notify.channels import NtfyChannel
    from .notify.policy import Urgency

    ntfy = NtfyChannel(_env_str("ARVEX_NTFY_TOPIC", ""), _env_str("ARVEX_NTFY_URL", ""),
                       _env_str("ARVEX_NTFY_TOKEN", ""))

    async def push(text: str) -> None:
        if ntfy.configured and not await ntfy.send(text, Urgency.NORMAL):
            log.warning("The push to the phone didn't go out")

    async def start(app: web.Application) -> None:
        guard = lifeguard.Lifeguard(keep_running=keep_running) if autopilot or keep_running else None
        app["lifeguard"] = asyncio.create_task(
            lifeguard.watch(guard, is_running, lambda: lifeline.last_exit(crash_file=CRASH_FILE), launch_arvex, push,
                            down=lifeguard.DownWatch(), by_owner=lambda: lifeline.stopped_by_owner(any_boot=True)),
            name="arvex-lifeguard")
        if guard is not None:
            log.info("ARVEX is opened again after a %s (at most 3 times a day).",
                     "crash, a closed window or a kill" if keep_running else "crash")
        if not ntfy.configured:
            log.info("ntfy isn't set up (ARVEX_NTFY_TOPIC), so no push goes out when ARVEX is down.")

    async def stop(app: web.Application) -> None:
        task = app.get("lifeguard")
        if task is not None:
            await starter_restart.stop_task(task, STOP_WAIT)  # bounded: a lost cancel can't hold up a handover
        await ntfy.close()

    app.on_startup.append(start)
    app.on_cleanup.append(stop)


def _log_to_file() -> None:
    """pythonw has no console, so the starter writes to logs/starter.log (kept small)."""
    handlers: list[logging.Handler] = []
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(LOG_FILE, maxBytes=256 * 1024, backupCount=1, encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # A phone asks GET /api/status every 3 s while ARVEX is closed (#930): a line for each would push the start
    # and crash history out of this small file. ARVEX quiets the same logger (arvex/main.py).
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    load_starter_env(PROJECT_ROOT / ".env")
    _log_to_file()
    after = starter_restart.after_pid(argv or [])
    if after is not None:
        log.info("A new starter, taking over from process %d", after)
    port = _env_int("ARVEX_STARTER_PORT", DEFAULT_STARTER_PORT)
    face_port = _env_int("ARVEX_PORT", DEFAULT_FACE_PORT)
    phone_port = _env_int("ARVEX_PHONE_PORT", DEFAULT_PHONE_PORT)
    refused = port_refused(port, face_port, phone_port)  # one of ARVEX's ports, or a second starter (#1097)
    if refused is not None:
        return refused

    async def running() -> bool:
        return await port_open(face_port) or await port_open(phone_port)

    async def phone_up() -> bool:  # `/` is ARVEX's own phone page only while its phone server answers
        return await port_open(phone_port)

    host_name = _env_str("ARVEX_PHONE_HOST", "")
    warn_about_phone_host(host_name, log)
    version = disk_version()  # the code this starter runs; a change on disk restarts it (#1968)
    app = create_starter_app(launch_arvex, running, host_name=host_name, is_starting=arvex_starting,
                             phone_up=phone_up, version=version)
    add_watchers(app, running, _env_bool("ARVEX_AUTOPILOT", False), _env_bool("ARVEX_KEEP_RUNNING", False))
    return starter_serve.run(app, port, version, _windows_env)  # on 127.0.0.1 only


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
