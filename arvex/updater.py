"""The out-of-process step of the self-update (#1304): `python -m arvex.updater --wait-pid N --trigger auto|voice`.

ARVEX starts this and then closes itself. Windows can't replace files a running Python has loaded, so the
update runs only after the old ARVEX has gone: wait for its process to end (plus a moment, because cmd reads
scripts\\run.bat as it goes), fast-forward the copy (arvex/update.py), note the result in data/update_status.json
and the action log, and start scripts\\run.bat again, whatever happened. A refused or failed update changes
nothing, and ARVEX still comes back on the commit it had.

Stdlib only plus arvex's own small modules. Nothing from a request reaches the command line.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import update
from .actionlog import ActionLog
from .config import PROJECT_ROOT
from .lifeline import pid_alive

log = logging.getLogger(__name__)

WAIT_FOR_EXIT = 120.0  # seconds to wait for the old ARVEX to end; past that it is still running: touch nothing
SETTLE = 2.0  # after the old process ends: its run.bat console reads the .bat file until it closes
POLL = 0.5
LOG_FILE = PROJECT_ROOT / "logs" / "updater.log"


def launch_arvex(root: Path) -> None:
    """Open scripts\\run.bat in a console of its own, as arvex/starter.py does."""
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)  # Windows only; 0 elsewhere
    env = {**os.environ, "ARVEX_UNATTENDED_START": "1"}  # nobody may be at the desk
    subprocess.Popen(["cmd.exe", "/c", str(root / "scripts" / "run.bat")], cwd=root, creationflags=flags,
                     close_fds=True, env=env)


def wait_for_exit(pid: int, *, alive: Callable[[int], bool] = pid_alive, sleep: Callable[[float], None] = time.sleep,
                  clock: Callable[[], float] = time.monotonic, limit: float = WAIT_FOR_EXIT) -> bool:
    """True once process `pid` is gone, False if it is still there after `limit` seconds."""
    deadline = clock() + limit
    while alive(pid):
        if clock() >= deadline:
            return False
        sleep(POLL)
    return True


def record_attempt(data_dir: Path, trigger: str, result: update.UpdateResult,
                   now: Callable[[], datetime] = datetime.now) -> None:
    """Put one attempt in data/update_status.json and the action log. Codes and short shas only."""
    when = now().astimezone().isoformat(timespec="seconds")
    update.write_record(data_dir, last={"from": result.from_sha, "to": result.to_sha, "result": result.outcome,
                                        "at": when, "trigger": trigger})
    try:
        asyncio.run(ActionLog(data_dir / "actions.jsonl").record(
            source="self_update", tool="self_update", args={"trigger": trigger},
            tier="confirm" if trigger == "voice" else "safe", decision="allowed",
            confirmed=True if trigger == "voice" else None, how="voice" if trigger == "voice" else "n/a",
            ok=result.ok, result=f"from {result.from_sha} to {result.to_sha}: {result.outcome}", trusted=True))
    except Exception as exc:  # noqa: BLE001 - the restart below matters more than the log line
        log.warning("Couldn't write the update to the action log (%s)", type(exc).__name__)


def run(root: Path, data_dir: Path, pid: int, trigger: str, *, alive: Callable[[int], bool] = pid_alive,
        sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
        launch: Callable[[Path], None] = launch_arvex, fetch: Callable[[Path], bool] = update.fetch,
        apply: Callable[[Path, Path], update.UpdateResult] = update.apply) -> int:
    """Wait, update, restart. Returns 0 when ARVEX was started again, 1 when it was still running (nothing done)."""
    if not wait_for_exit(pid, alive=alive, sleep=sleep, clock=clock):
        log.error("ARVEX (process %d) did not close in time; the update was not started", pid)
        return 1
    sleep(SETTLE)
    if not fetch(root):
        log.warning("Couldn't fetch before updating; using what the last fetch brought")
    try:
        result = apply(root, update.venv_python(root))
    except Exception as exc:  # noqa: BLE001 - whatever happens, ARVEX has to come back
        log.error("The update failed (%s)", type(exc).__name__)
        result = update.UpdateResult("merge_failed", None, None)
    log.info("Update from %s to %s: %s", result.from_sha, result.to_sha, result.outcome)
    record_attempt(data_dir, trigger, result)
    try:
        launch(root)
    except OSError as exc:
        log.error("Couldn't start ARVEX again (%s). Open scripts\\run.bat.", type(exc).__name__)
        return 1
    return 0


def _log_to_file() -> None:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Update this copy of ARVEX once the running one has closed.")
    parser.add_argument("--wait-pid", type=int, required=True)
    parser.add_argument("--trigger", choices=("auto", "voice"), default="auto")
    args = parser.parse_args(argv)
    _log_to_file()
    return run(PROJECT_ROOT, PROJECT_ROOT / "data", args.wait_pid, args.trigger)


if __name__ == "__main__":
    sys.exit(main())
