"""Watch feed: ARVEX keeps the HQ WATCH feed running (#1504).

`scripts/bug_watch_feed.py --loop 60` writes the live numbers behind HQ WATCH and the bug tracker. It used to be
started by hand, so whenever that window or session closed, HQ went stale (15 hours on 10 Nov). Now ARVEX starts
it when ARVEX starts, and checks every CHECK_SECONDS: if the feed's file is older than STALE_SECONDS, it starts
the feed again. The feed runs as its own hidden process, so it keeps going if ARVEX restarts. ARVEX keeps the
handle of the feed it started: one that is still running but no longer writing is stopped before a new one starts,
so there is never more than one. The feed's errors go to logs/watch_feed.log.

On the office PC (DILSHAN): it stays off unless the folder of ARVEX_WATCH_FEED_OUT (default
C:\\gitea\\www\\office\\bugs) exists. `ARVEX_WATCH_FEED=0` turns it off.

On the other laptop (PRIVATE, #1905): when ARVEX_WATCH_PUSH_URL is set, the same feed runs as host "private" and writes
data/watch/events.json, and each round it pushes an allowlisted copy to the office server over Tailscale
(scripts/bug_watch_push.py refuses any address off the tailnet). Without that URL it stays off. If the server is
unreachable the local file stays and the feed retries next round; ARVEX is never slowed, the feed is its own process.

No Claude call. What the feed does: it writes this PC's health, spend and log problems into that folder,
which is served on the tailnet, and it reads YouTube's public channel feeds about once an hour (no key, no sign-in).
It gets ARVEX's environment without the secrets.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from ..config import PROJECT_ROOT
from . import Skill, SkillContext, env_bool, env_str

log = logging.getLogger(__name__)

DEFAULT_OUT = r"C:\gitea\www\office\bugs\events.json"
STALE_SECONDS = 180.0  # the feed writes every 60 s
CHECK_SECONDS = 300.0
STOP_SECONDS = 5.0  # how long to wait for a stuck feed to end before starting the next
PRIVATE_OUT = PROJECT_ROOT / "data" / "watch" / "events.json"
FEED = PROJECT_ROOT / "scripts" / "bug_watch_feed.py"
FEED_LOG = PROJECT_ROOT / "logs" / "watch_feed.log"
SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD")


class Feed(Protocol):
    """The part of subprocess.Popen the skill uses."""

    returncode: int | None

    def poll(self) -> int | None:
        ...

    def terminate(self) -> None:
        ...

    def wait(self, timeout: float | None = None) -> int:
        ...


def feed_command(out: Path, root: Path = PROJECT_ROOT) -> list[str]:
    cmd = [sys.executable, str(FEED), "--root", str(root), "--out", str(out), "--loop", "60"]
    if out == PRIVATE_OUT:  # PRIVATE: its own feed, tagged private; the feed pushes it to ARVEX_WATCH_PUSH_URL
        cmd += ["--host", "private", "--no-videos"]
    return cmd


def feed_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """ARVEX's environment without its secrets: the feed reads local files and needs none of them."""
    env = dict(os.environ if env is None else env)
    return {k: v for k, v in env.items() if not any(m in k.upper() for m in SECRET_MARKERS)}


def is_stale(out: Path, now: float | None = None) -> bool:
    try:
        age = (time.time() if now is None else now) - out.stat().st_mtime
    except OSError:
        return True
    return age > STALE_SECONDS


def start_feed(out: Path) -> Feed:
    # DETACHED_PROCESS already means no console window; CREATE_NEW_PROCESS_GROUP keeps ARVEX's Ctrl+C away from it.
    flags = 0
    for name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP"):
        flags |= getattr(subprocess, name, 0)  # Windows only; 0 elsewhere
    FEED_LOG.parent.mkdir(parents=True, exist_ok=True)
    with FEED_LOG.open("w", encoding="utf-8") as errors:  # the child keeps its own handle
        return subprocess.Popen(feed_command(out), cwd=PROJECT_ROOT, creationflags=flags, close_fds=True,
                                env=feed_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors)


class WatchFeedSkill(Skill):
    name = "watch_feed"

    def __init__(self, start: Callable[[Path], Feed] | None = None, sleep=asyncio.sleep) -> None:
        self._start = start or start_feed
        self._sleep = sleep
        self._task: asyncio.Task | None = None
        self._proc: Feed | None = None
        self.out = Path(DEFAULT_OUT)
        self.starts = 0

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_WATCH_FEED", True):
            log.info("Watch feed: off (ARVEX_WATCH_FEED=0)")
            return False
        self.out = Path(env_str("ARVEX_WATCH_FEED_OUT", DEFAULT_OUT))
        if not FEED.is_file():
            return False
        if not self.out.parent.is_dir():  # not the office PC
            if not env_str("ARVEX_WATCH_PUSH_URL", ""):
                return False  # nothing to keep running
            self.out = PRIVATE_OUT
        self.tick()
        try:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="arvex-watch-feed")
        except RuntimeError:
            pass  # no loop (a test calling tick() itself)
        return True

    def _stop_old_feed(self) -> bool:
        """Before a new start: say why the last feed stopped, or stop it if it runs without writing.
        False when it is still running, so no second feed starts next to it."""
        proc = self._proc
        if proc is None:
            return True
        code = proc.poll()
        if code is not None:
            log.warning("Watch feed: it stopped (exit code %s), see %s", code, FEED_LOG)
            self._proc = None
            return True
        log.warning("Watch feed: it runs but its file is stale; stopping it (see %s)", FEED_LOG)
        proc.terminate()
        try:
            proc.wait(timeout=STOP_SECONDS)
        except subprocess.TimeoutExpired:
            log.warning("Watch feed: the old feed didn't stop in %.0f s; trying again next check", STOP_SECONDS)
            return False
        self._proc = None
        return True

    def tick(self) -> bool:
        """Start the feed if its file is stale, after stopping the one ARVEX started before. True when started."""
        if not is_stale(self.out) or not self._stop_old_feed():
            return False
        try:
            self._proc = self._start(self.out)
        except OSError as exc:
            log.warning("Watch feed: couldn't start it (%s)", type(exc).__name__)
            return False
        self.starts += 1
        log.info("Watch feed: started it (its file was stale or missing)")
        return True

    async def _loop(self) -> None:
        while True:
            await self._sleep(CHECK_SECONDS)
            try:
                await asyncio.to_thread(self.tick)  # stat, Popen and a stuck feed's wait stay off the event loop
            except Exception as exc:  # noqa: BLE001 - one bad check never stops the checks
                log.warning("Watch feed check failed (%s)", type(exc).__name__)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
