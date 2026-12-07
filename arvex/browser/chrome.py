"""Chrome's lifecycle for ARVEX's own browser: find it, start it, and find its debugging port.

ARVEX uses a Chrome profile of its own (`ARVEX_CHROME_DIR`), because Chrome 136 and later ignore
`--remote-debugging-port` on the default profile. The port is `ARVEX_CHROME_PORT`, or 0 so Chrome
picks a free one and writes it to `<profile>/DevToolsActivePort`. ARVEX only ever attaches to its
own profile's port, never to another Chrome.

Chrome binds the port to 127.0.0.1. This module never passes `--remote-debugging-address` or
`--remote-allow-origins`: the origin check is what stops web pages talking to the port. While it
runs, any program running as Dilshan could drive this profile, so the setup note says so.

No Playwright import here.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_PROFILE = Path("data") / "chrome-profile"
START_WAIT = 8.0  # seconds to wait for Chrome to write its port after a cold start
SW_SHOWNOACTIVATE = 4  # show the window without taking focus from the one in front

# Flags that would open the port to other machines or to web pages. Never on our command line.
FORBIDDEN_FLAGS = ("--remote-debugging-address", "--remote-allow-origins")


class ChromeMissing(RuntimeError):
    """chrome.exe isn't installed where ARVEX looks."""


def chrome_command(exe: str, profile_dir: Path, port: int = 0,
                   position: tuple[int, int] | None = None) -> list[str]:
    """The command line for ARVEX's Chrome. A list, never a shell string.

    The two background flags keep a window behind others rendering, so screenshots work. They are
    not a disguise: the user agent and the automation flag are left alone.
    """
    if not 0 <= int(port) <= 65535:
        raise ValueError("port out of range")
    args = [exe, f"--user-data-dir={Path(profile_dir).resolve()}", f"--remote-debugging-port={int(port)}",
            "--no-first-run", "--no-default-browser-check",
            "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding"]
    if position is not None:
        args.append(f"--window-position={int(position[0])},{int(position[1])}")
    args.append("about:blank")
    return args


def read_active_port(profile_dir: Path) -> int | None:
    """The port Chrome wrote to `<profile>/DevToolsActivePort`, or None when there is no usable one."""
    try:
        first = (Path(profile_dir) / "DevToolsActivePort").read_text(encoding="utf-8").splitlines()[0]
        port = int(first.strip())
    except (OSError, IndexError, ValueError):
        return None
    return port if 0 < port <= 65535 else None


def forget_port(profile_dir: Path) -> None:
    """Remove a stale DevToolsActivePort left by a Chrome that was closed."""
    try:
        (Path(profile_dir) / "DevToolsActivePort").unlink()
    except OSError:
        pass


def launch(args: list[str]) -> None:
    """Start Chrome without taking focus. Windows may still bring the first window forward."""
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        info = subprocess.STARTUPINFO()  # type: ignore[attr-defined]
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # type: ignore[attr-defined]
        info.wShowWindow = SW_SHOWNOACTIVATE
        kwargs["startupinfo"] = info
    subprocess.Popen(args, **kwargs)  # a list, never a shell


class Chrome:
    """Starts ARVEX's Chrome on demand and says which local port to attach to."""

    def __init__(self, profile_dir: Path = DEFAULT_PROFILE, port: int = 0,
                 find: Callable[[], str | None] | None = None, start: Callable[[list[str]], None] = launch,
                 position: Callable[[], tuple[int, int] | None] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.profile_dir = Path(profile_dir)
        self.port = port
        if find is None:
            from ..apps import find_chrome
            find = find_chrome
        self.find = find
        self.start = start
        self.position = position or (lambda: None)
        self.clock = clock

    def known_port(self) -> int | None:
        """The port of a Chrome already running on our profile (it may be stale; attaching tells)."""
        if self.port:
            return self.port if read_active_port(self.profile_dir) is not None else None
        return read_active_port(self.profile_dir)

    async def start_new(self) -> int:
        """Start Chrome on our profile and wait for its port. Raises ChromeMissing or TimeoutError."""
        exe = self.find()
        if not exe:
            raise ChromeMissing("chrome.exe not found")
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        forget_port(self.profile_dir)
        args = chrome_command(exe, self.profile_dir, self.port, self.position())
        log.info("Starting ARVEX's Chrome")
        self.start(args)
        deadline = self.clock() + START_WAIT
        while self.clock() < deadline:
            port = read_active_port(self.profile_dir)
            if port is not None:
                return self.port or port
            await asyncio.sleep(0.1)
        raise TimeoutError("Chrome did not open its debugging port")
