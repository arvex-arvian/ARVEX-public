"""What the starter checks and runs: ARVEX's process, its ports and the start commands (#807, #930, #1439).
Moved out of `starter.py` (#1730)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path, PureWindowsPath

from .config import PROJECT_ROOT

log = logging.getLogger("arvex.starter")  # the name its lines had before the split

PROBE_TIMEOUT = 1.0
DEFAULT_STARTER_PORT = 8767
DEFAULT_FACE_PORT = 8765  # ARVEX_PORT's default in arvex/config.py
_ARVEX_MODULES = ("arvex", "arvex.__main__", "arvex.main")
_ARVEX_EXES = ("arvex.exe", "arvex")  # the `arvex` script pip installs from pyproject.toml


def is_arvex_command(cmdline: list[str]) -> bool:
    """Whether a command line is ARVEX itself, not the starter (`-m arvex.starter`): `python -m arvex ...`
    (also `-m arvex.__main__` or `-m arvex.main`) or the installed `arvex.exe` script (#1097)."""
    if cmdline and PureWindowsPath(cmdline[0]).name.lower() in _ARVEX_EXES:
        return True
    return any(arg == "-m" and nxt in _ARVEX_MODULES for arg, nxt in zip(cmdline, cmdline[1:], strict=False))


def is_starter_command(cmdline: list[str]) -> bool:
    """Whether a command line is the starter (`-m arvex.starter`), from any python or pythonw (#1097)."""
    return any(arg == "-m" and nxt == "arvex.starter" for arg, nxt in zip(cmdline, cmdline[1:], strict=False))


def arvex_process_running() -> bool:
    """Whether a `python -m arvex` process is running on this PC. Read-only: nothing is stopped or changed."""
    try:
        import psutil  # lazy: tests pass a fake check instead
    except ImportError:
        return False
    try:
        for proc in psutil.process_iter(["cmdline"]):
            if is_arvex_command(proc.info.get("cmdline") or []):
                return True
    except (psutil.Error, OSError) as exc:
        log.debug("Couldn't list processes (%s)", type(exc).__name__)
    return False


async def arvex_starting() -> bool:
    return await asyncio.to_thread(arvex_process_running)


def run_bat_command(root: Path = PROJECT_ROOT) -> list[str]:
    """The one command the starter ever runs. Fixed: nothing from a request goes into it."""
    return ["cmd.exe", "/c", str(root / "scripts" / "run.bat")]


def hidden_command(root: Path = PROJECT_ROOT) -> list[str]:
    """ARVEX with no console window: not run.bat, whose `pause` on an error would wait for nobody."""
    return [str(root / ".venv" / "Scripts" / "python.exe"), "-m", "arvex"]


async def port_open(port: int, host: str = "127.0.0.1", timeout: float = PROBE_TIMEOUT) -> bool:
    """Whether something on this PC answers on `port` (ARVEX's face or phone server)."""
    try:
        _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()
    return True


def clashing_port(port: int, face_port: int, phone_port: int) -> str | None:
    """The setting the starter's port collides with, if any: it would then think ARVEX is always running."""
    return {face_port: "ARVEX_PORT", phone_port: "ARVEX_PHONE_PORT"}.get(port)
