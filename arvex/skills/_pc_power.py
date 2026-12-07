"""The PC skill's sleep and shutdown: the delayed, cancellable power action and the CONFIRM tool (#1748)."""

from __future__ import annotations

import asyncio
import logging

from ..tools import Tier, ToolContext, ToolResult
from ._pc_adapter import PcAdapter
from ._pc_text import _PC_WORD, NEED_PC_WORD, POWER_DELAY
from ._pc_tools import _PcTool

log = logging.getLogger("arvex.skills.pc")  # the name it logged under before the split (#1748)


class PowerScheduler:
    """Holds the one pending sleep or shutdown, so a cancel can stop it during the delay."""

    def __init__(self, delay: float = POWER_DELAY) -> None:
        self.delay = delay
        self.task: asyncio.Task | None = None

    @property
    def pending(self) -> bool:
        return self.task is not None and not self.task.done()

    def start(self, call) -> None:
        self.cancel()
        self.task = asyncio.ensure_future(self._after_delay(call))
        self.task.add_done_callback(self._done)

    async def _after_delay(self, call) -> None:
        await asyncio.sleep(self.delay)
        await asyncio.to_thread(call)

    @staticmethod
    def _done(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.error("PC power action failed", exc_info=task.exception())

    def cancel(self) -> bool:
        was = self.pending
        if self.task is not None:
            self.task.cancel()
        self.task = None
        return was


class PowerTool(_PcTool):
    name = "pc_power"
    description = ("Put the PC itself to sleep or shut it down. Only when the user names the computer, PC or "
                   "laptop. For 'go to sleep' or 'sleep mode' use the sleep tool, which is for you, not the PC. "
                   "The user is asked for a yes first.")
    input_schema = {"type": "object",
                    "properties": {"action": {"type": "string", "enum": ["sleep", "shutdown"]}},
                    "required": ["action"]}
    tier = Tier.CONFIRM

    def __init__(self, adapter: PcAdapter, scheduler: PowerScheduler) -> None:
        super().__init__(adapter)
        self.scheduler = scheduler

    @staticmethod
    def summary(args: dict) -> str:
        return "Shut down the PC" if args.get("action") == "shutdown" else "Put the PC to sleep"

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).lower()
        if action not in ("sleep", "shutdown"):
            return ToolResult("Say sleep or shutdown.", ok=False)
        # Hard guard: what the user said, never the model's words, must name the machine.
        if not _PC_WORD.search(ctx.user_text):
            return ToolResult(NEED_PC_WORD, ok=False)
        if ctx.cancelled.is_set():
            return ToolResult("Cancelled.", ok=False)
        self.scheduler.start(getattr(self.adapter, action))
        return ToolResult("Going to sleep now." if action == "sleep" else "Shutting down.")
