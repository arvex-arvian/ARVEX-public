"""ARVEX link (#2000): opening and closing ARVEX on this PC, for arvex_link.py's server. Only ARVEX's own
processes are ever closed (CLOSE_SCRIPT), and only `-m arvex` is ever started."""
from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path

from arvex_link_wire import (
    BREAKAWAY,
    CLOSE_SCRIPT,
    HERE,
    NO_WINDOW,
    OPEN_AGAIN_S,
    RUNNING_SCRIPT,
    SHOW_PORT,
    log,
    stop_file,
)


class Arvex:
    """Opening and closing ARVEX on this PC."""

    def __init__(self, root: Path, bind: str) -> None:
        self.root, self.bind = root, bind
        self.opened = float("-inf")

    def listening(self) -> bool:
        """ARVEX's show link is up: its port can't be bound by us."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.bind((self.bind, SHOW_PORT))
            except OSError:
                return True
        return False

    def _powershell(self, script: str) -> str:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                           text=True, timeout=20, creationflags=NO_WINDOW)
        return r.stdout.strip()

    def open(self) -> str:
        if time.monotonic() - self.opened < OPEN_AGAIN_S:
            return "already opening"
        out = self._powershell(RUNNING_SCRIPT)
        if not out.isdigit():
            return "couldn't check, not opened"
        if int(out):
            return "already open"
        self._black()
        exe = self.root / ".venv" / "Scripts" / "pythonw.exe"
        argv = [str(exe), "-m", "arvex"]
        try:
            subprocess.Popen(argv, cwd=str(self.root), creationflags=NO_WINDOW | BREAKAWAY, close_fds=True)
        except OSError:  # this helper's job doesn't allow breaking away
            subprocess.Popen(argv, cwd=str(self.root), creationflags=NO_WINDOW, close_fds=True)
        self.opened = time.monotonic()
        return "opening"

    def _black(self) -> None:
        """Black screens at the click, until ARVEX has loaded (arvex_black.py); ARVEX opens without it too."""
        script = HERE / "arvex_black.py"
        if not script.exists():
            return
        try:
            subprocess.Popen([sys.executable, str(script), "on"], creationflags=NO_WINDOW, close_fds=True)
        except OSError as exc:
            log(f"black at the click failed ({type(exc).__name__})")

    def close(self) -> str:
        n = len(self._powershell(CLOSE_SCRIPT).split())
        self.opened = float("-inf")
        stop_file().write_text("stop")
        return f"closed ({n} processes)" if n else "already closed"
