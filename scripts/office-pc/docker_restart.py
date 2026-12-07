"""Restart a stuck Docker Desktop (#2137; Dilshan, 23 Nov: "restart it without asking"). docker_guard.py re-exports
both names, and docker_pause.py calls them through it, so a test can patch `docker_guard.restart_docker`."""
from __future__ import annotations

import os
import subprocess

RESTART_GAP = 30 * 60  # a Docker still down this long after a restart gets another
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # the Delivery Lead runs under pythonw: no console flashes


def restart_docker() -> None:
    """Starts `docker desktop restart` and doesn't wait: it takes minutes, longer than a round step."""
    if os.environ.get("PYTEST_CURRENT_TEST"):  # 27 Nov: a test run restarted PRIVATE's real Docker Desktop
        raise OSError("no real Docker restart under tests")
    subprocess.Popen(["docker", "desktop", "restart"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=NO_WINDOW)
