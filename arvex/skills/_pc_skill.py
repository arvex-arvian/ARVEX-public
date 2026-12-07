"""The PC skill's setup, its tools, and the cancel of a pending power action, as a mixin for `PcSkill` (#1748)."""

from __future__ import annotations

import logging

from ..tools import Tool
from . import SkillContext
from ._pc_adapter import UnavailableAdapter
from ._pc_power import PowerTool
from ._pc_text import _CANCEL
from ._pc_tools import BrightnessTool, LockTool, MediaTool, VolumeTool
from ._pc_windows import make_adapter

log = logging.getLogger("arvex.skills.pc")  # the name it logged under before the split (#1748)


class _SkillMixin:
    def setup(self, ctx: SkillContext) -> bool:
        if self.adapter is None:
            self.adapter = make_adapter()
        if isinstance(self.adapter, UnavailableAdapter):
            log.info("PC control is unavailable here (%s); the tools will say so", self.adapter.why)
        return True

    def tools(self) -> list[Tool]:
        if self.adapter is None:
            self.adapter = make_adapter()
        return [VolumeTool(self.adapter), MediaTool(self.adapter), BrightnessTool(self.adapter),
                LockTool(self.adapter), PowerTool(self.adapter, self.scheduler)]

    def match(self, text: str):
        """Only a cancel of a power action that is still in its 3 seconds."""
        if self.scheduler.pending and _CANCEL.fullmatch(text.strip()):
            return "cancel"
        return None

    async def run(self, ctx: SkillContext, request) -> str:
        return "Cancelled." if self.scheduler.cancel() else "Nothing to cancel."
