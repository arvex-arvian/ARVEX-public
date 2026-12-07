"""PC health: "how's the PC doing?" answered locally, and optional alerts when the PC needs attention.

Read-only: battery, the space on local fixed drives, CPU percent and memory percent through `psutil`.
No shell, no subprocess, no network. Alerts go through the notifier, are off by default
(`ARVEX_PC_HEALTH_ALERTS=1` turns them on at start-up, the voice command until restart) and each one fires
once until the reading recovers.

The readers and limits are in `pc_health_readers.py`, the readings and summary in `pc_health_summary.py` (#1750).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable

from . import Skill, SkillContext, env_bool
from .pc_health_readers import (  # noqa: F401 - moved there (#1750), re-exported
    BATTERY_LOW,
    BATTERY_OK,
    DISK_LOW,
    DISK_OK,
    LOAD_HIGH,
    LOAD_OK,
    READ_TIMEOUT,
    Battery,
    Disk,
    HealthReader,
    PsutilReader,
    _system_letter,
)
from .pc_health_summary import HealthSummary

log = logging.getLogger(__name__)

CHECK_INTERVAL = 60.0  # seconds between background checks
SUSTAINED = 300.0  # CPU or memory must stay high this long (seconds) before an alert

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")
_STATUS = re.compile(
    r"(?:hows|how is) (?:the|my) (?:pc|computer|laptop)(?: doing| going| running)?"
    r"|(?:the |my )?(?:pc|computer) (?:status|health check)"
    r"|(?:give me |whats )(?:the |my )?(?:pc|computer) status")
_SWITCH = re.compile(r"turn (on|off) (?:the |my )?(?:pc|computer) health alerts?")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    return " ".join(_FILLER.sub(" ", t).split())


class PcHealthSkill(HealthSummary, Skill):
    name = "pc_health"

    def __init__(self) -> None:
        self.reader: HealthReader = PsutilReader()  # a test swaps in a fake reader and clock
        self.clock: Callable[[], float] = time.monotonic
        self.interval = CHECK_INTERVAL
        self.alerts_on = False
        self._ctx = SkillContext()
        self._task: asyncio.Task | None = None
        self._fired: set[str] = set()
        self._high_since: dict[str, float] = {}

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        if env_bool("ARVEX_PC_HEALTH_ALERTS", False):
            self.alerts_on = True
            self._ensure_checker()
        return True

    async def close(self) -> None:
        self.alerts_on = False
        task, self._task = self._task, None
        # Before Python 3.12, asyncio.wait_for drops a cancel that lands just as its call finishes, and the
        # checker would then sleep out the interval: cancel again until it really stops (#946).
        while task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=0.1)

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _STATUS.fullmatch(t):
            return "status"
        if m := _SWITCH.fullmatch(t):
            return m.group(1)
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "status":
            return await self.summary()
        if request == "on":
            self.alerts_on = True
            self._ensure_checker()
            return "PC health alerts on."
        self.alerts_on = False
        self._fired.clear()
        self._high_since.clear()
        return "PC health alerts off."

    # -- the background checker

    def _ensure_checker(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a test calling tick() itself)
        self._task = loop.create_task(self._check_loop(), name="arvex-pc-health")
        self._task.add_done_callback(_log_failure)

    async def _check_loop(self) -> None:
        while self.alerts_on:
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad pass never stops the checker
                log.warning("The PC health check failed (%s)", type(exc).__name__)
            await asyncio.sleep(self.interval)

    async def tick(self) -> list[str]:
        """One pass: send the alerts that are newly due. Returns what was sent."""
        notifier = self._ctx.notifier
        if not self.alerts_on or notifier is None:
            return []  # the notifier is attached after skills start; wait rather than lose an alert
        r = await self._readings()
        now = self.clock()
        due: list[str] = []

        def once(key: str, bad: bool, recovered: bool, text: str) -> None:
            if key in self._fired:
                if recovered:
                    self._fired.discard(key)
            elif bad:
                self._fired.add(key)  # marked before sending: it can only fire once
                due.append(text)

        b = r["battery"]
        if b is not None:
            once("battery", b.percent < BATTERY_LOW and not b.charging, b.charging or b.percent >= BATTERY_OK,
                 f"Heads up, the battery is at {round(b.percent)} percent and not charging.")
        for d in r["disks"] or []:
            once(f"disk:{d.letter}", d.free_percent < DISK_LOW, d.free_percent >= DISK_OK,
                 f"Heads up, the {d.letter} drive has under {round(DISK_LOW)} percent free.")
        for key, value, label in (("cpu", r["cpu"], "the CPU"), ("memory", r["memory"], "memory")):
            if value is None or value <= LOAD_HIGH:
                self._high_since.pop(key, None)  # not high, or unreadable: the run of high readings is broken
            else:
                self._high_since.setdefault(key, now)
            held = now - self._high_since[key] if key in self._high_since else 0.0
            once(key, held >= SUSTAINED, value is not None and value < LOAD_OK,
                 f"Heads up, {label} has been above {round(LOAD_HIGH)} percent for {round(SUSTAINED / 60)} minutes.")

        for text in due:
            try:
                await asyncio.wait_for(notifier.notify(text), READ_TIMEOUT)
            except Exception as exc:  # noqa: BLE001 - the alert is marked fired already
                log.warning("A PC health alert could not be sent (%s)", type(exc).__name__)
        return due


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The PC health checker stopped", exc_info=task.exception())
