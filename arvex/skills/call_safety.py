"""Answer "are calls recorded?" with ARVEX's own line, no Claude call (#1362).

The rules live in `arvex/calls/safety.py`; this skill only speaks the recording one.
"""

from __future__ import annotations

from ..calls.safety import RECORDING_OFF_REPLY, is_recording_question, recording_allowed
from . import Skill, SkillContext


class CallSafetySkill(Skill):
    name = "call_safety"

    def setup(self, ctx: SkillContext) -> bool:
        recording_allowed()  # warns once at start if ARVEX_CALL_RECORDING was switched on
        return True

    def match(self, text: str) -> str | None:
        return "recording" if is_recording_question(text) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        return RECORDING_OFF_REPLY
