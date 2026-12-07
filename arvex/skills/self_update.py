"""Keep this copy of ARVEX up to date (#1304): "are you up to date?" and "update yourself".

Every 30 minutes (and when asked) the copy fetches `origin/main` and counts how many commits it is behind.
When it is behind and ARVEX has been idle for 10 minutes (not listening, thinking or speaking, no confirm prompt,
job, notes or autopilot routine), it checks that a fast-forward is safe (arvex/update.py) and hands over to
`python -m arvex.updater`, which waits for ARVEX to close, updates, and starts it again. Anything unsafe (local
commits, edited files, a folder of Dilshan's in the way) is refused, changes nothing and is said in plain words.

"ARVEX, update yourself" does the same after a spoken yes. `ARVEX_AUTO_UPDATE=0` stops the automatic update; the
voice commands keep working. The face gets only the existing sleeping state before the restart, and idle again
when the new ARVEX connects.

The voice commands and the hand-over are in `self_update_voice.py` (#1750).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from .. import update
from ..config import PROJECT_ROOT
from . import Question, Skill, SkillContext, env_bool
from .self_update_voice import (  # noqa: F401 - moved there (#1750), re-exported
    _STATUS,
    _UPDATE,
    ASK_FETCH,
    HANDOFF_WAIT,
    SAID_CANT_START,
    SAID_CONFIRMED,
    SAID_NOT_NOW,
    SAID_UNKNOWN,
    SAID_UP_TO_DATE,
    Exit,
    Spawn,
    UpdateByVoice,
    _log_failure,
    _plain,
    behind_line,
    refusal_line,
    request_exit,
    spawn_updater,
)

log = logging.getLogger(__name__)

CHECK_SECONDS = 30.0  # the timer's tick; the idle gate and the fetch interval count in this clock
FETCH_EVERY = 1800.0
BACKGROUND_FETCH = 25.0  # a background fetch may take this long (it runs off the event loop)
STALE_AFTER = 7200.0  # a fetched count older than this is not told as if it were current
RETRY_AFTER = 3600.0  # after the updater failed to start


class SelfUpdateSkill(UpdateByVoice, Skill):
    name = "self_update"
    order = 60

    def __init__(self, root: Path | None = None, data_dir: Path | None = None, *,
                 spawn: Spawn | None = None, exit_: Exit | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 gate: update.IdleGate | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        self.root = root or PROJECT_ROOT
        self.data_dir = data_dir
        self.auto = True
        self.spawn = spawn or spawn_updater
        self.exit = exit_ or request_exit
        self.sleep = sleep
        self.gate = gate or update.IdleGate()
        self.clock = clock or self.gate.clock
        self._ctx: SkillContext | None = None
        self._good: update.UpdateStatus | None = None  # the newest status that really fetched
        self._good_at = 0.0
        self._last_fetch: float | None = None
        self._blocked: tuple[str | None, update.Refusal] | None = None  # (target, why): logged once per target
        self._question: Question | None = None
        self._handing_over = False
        self._retry_at = 0.0
        self._timer: asyncio.Task | None = None
        self._handoff_task: asyncio.Task | None = None

    # -- set up and shut down

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        if self.data_dir is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.data_dir = Path(db_path).parent if db_path else self.root / "data"
        if not (self.root / ".git").exists():
            log.info("Self-update is off: this folder is not a git copy.")
            return False
        self.auto = env_bool("ARVEX_AUTO_UPDATE", True)
        if self.auto:
            self._ensure_timer()
        else:
            log.info("Automatic updates are off (ARVEX_AUTO_UPDATE=0); \"update yourself\" still works.")
        return True

    def _ensure_timer(self) -> None:
        if self._timer is not None and not self._timer.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop yet (a test calling tick() itself)
        self._timer = loop.create_task(self._loop(), name="arvex-self-update")
        self._timer.add_done_callback(_log_failure)

    async def close(self) -> None:
        for name in ("_timer", "_handoff_task"):
            task = getattr(self, name)
            setattr(self, name, None)
            if task is not None and task is not asyncio.current_task():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

    # -- the timer

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad look never stops the timer
                log.warning("The update check failed (%s)", type(exc).__name__)
            await self.sleep(CHECK_SECONDS)

    async def tick(self) -> str:
        """One look. Returns what it did: "", "fetched", "waiting", "blocked" or "handed over"."""
        if self._handing_over or self._ctx is None:
            return ""
        did = ""
        now = self.clock()
        if self._last_fetch is None or now - self._last_fetch >= FETCH_EVERY:
            self._last_fetch = now
            await self._read(fetch_first=True, limit=BACKGROUND_FETCH)
            did = "fetched"
        current = self._good
        if not self.auto or current is None or not current.behind:
            return did
        if not self.gate.observe(update.is_idle(self._ctx.assistant, self._ctx.hub)) or now < self._retry_at:
            return "waiting"
        if update.already_failed(self._data(), current):
            return did
        why = await asyncio.to_thread(update.precheck, self.root)
        if why is not None:
            if self._blocked != (current.target, why):
                self._blocked = (current.target, why)
                log.info("Update to %s not done: %s", current.target, why.value)
            return "blocked"
        if not update.is_idle(self._ctx.assistant, self._ctx.hub):  # he may have spoken while precheck ran
            return "waiting"
        log.info("Updating from %s to %s (idle)", current.head, current.target)
        if await self._hand_over("auto"):
            return "handed over"
        self._retry_at = now + RETRY_AFTER  # the updater wouldn't start: not every 30 s
        return "waiting"

    # -- reading how far behind the copy is

    def _data(self) -> Path:
        assert self.data_dir is not None
        return self.data_dir

    async def _read(self, *, fetch_first: bool, limit: float) -> update.UpdateStatus | None:
        """Fetch (when asked) and count, off the event loop, within `limit` seconds. None if it timed out."""
        try:
            found = await asyncio.wait_for(asyncio.to_thread(
                update.status, self.root, fetch_first=fetch_first, timeout=limit), limit + 1.0)
        except asyncio.TimeoutError:
            return None
        if found.fetched and found.behind is not None:
            self._good, self._good_at = found, self.clock()
            update.write_record(self._data(), head=found.head, target=found.target, behind=found.behind,
                                checked_at=found.checked_at.isoformat(timespec="seconds"))
        return found

    def _known(self) -> update.UpdateStatus | None:
        """The newest count that came from a real fetch, unless it is too old to tell as current."""
        if self._good is None or self.clock() - self._good_at > STALE_AFTER:
            return None
        return self._good
