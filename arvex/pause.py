"""The "tools paused" switch behind the stop-everything command.

One object holds the flag. The brain checks it before running a tool, and the job
manager checks it before starting a job. It is off at every start-up and is never
saved: a restart begins with tools on.
"""

from __future__ import annotations

TOOLS_PAUSED_MESSAGE = "Tools are paused."


class ToolsPaused(Exception):
    """Tools are paused, so nothing new may start."""


class ToolPause:
    def __init__(self) -> None:
        self.paused = False

    def pause(self) -> bool:
        """Pause tools. Returns True if they were on before (safe to call again)."""
        changed = not self.paused
        self.paused = True
        return changed

    def resume(self) -> bool:
        """Turn tools back on. Returns True if they were paused before."""
        changed = self.paused
        self.paused = False
        return changed

    def check(self) -> None:
        if self.paused:
            raise ToolsPaused(TOOLS_PAUSED_MESSAGE)
