"""Guest mode commands (#132): "guest mode off", "guest mode on", "is guest mode on?".

Only Dilshan's voice can switch it off (a real `match`, or the hotkey / typed turn in `actions` mode), the same
rule as any CONFIRM command. The change lasts until ARVEX restarts: ARVEX_GUEST_MODE in .env stays the setting.
A guest voice never reaches this skill: the assistant answers those turns itself.
"""

from __future__ import annotations

import logging

from ..guest import (
    ALREADY_OFF,
    ALREADY_ON,
    ASK_OFF,
    ASK_ON,
    ASK_ON_LOCK_OFF,
    ASK_ON_NO_PRINT,
    GUEST_OFF,
    GUEST_ON,
    guest_command,
)
from ..intent import Target
from ..tools import Tier
from . import Skill, SkillContext

log = logging.getLogger(__name__)


class GuestModeSkill(Skill):
    name = "guest_mode"
    targets = (
        Target("guest_mode_on", "Turn guest mode on: voices ARVEX doesn't know get simple answers only.",
               ("guest mode on", "turn on guest mode", "switch guest mode on", "enable guest mode",
                "start guest mode", "put guest mode on", "go into guest mode", "activate guest mode",
                "guest mode please"),
               phrase="guest mode on"),
        Target("guest_mode_off", "Turn guest mode off.",
               ("guest mode off", "turn off guest mode", "switch guest mode off", "disable guest mode",
                "stop guest mode", "end guest mode", "no more guest mode", "deactivate guest mode",
                "leave guest mode"),
               phrase="guest mode off"),
    )

    def match(self, text: str) -> str | None:
        return guest_command(text)

    def tier_for(self, request: str) -> Tier:
        return Tier.CONFIRM if request == "off" else Tier.SAFE  # turning a guard off needs his voice

    async def run(self, ctx: SkillContext, request: str) -> str:
        assistant = ctx.assistant
        brain = getattr(assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:
            return "Guest mode isn't available right now."
        current = policy.guest_mode
        if request == "ask":
            if not current:
                return ASK_OFF
            if policy.voice_lock == "off":
                return ASK_ON_LOCK_OFF
            verifier = getattr(assistant, "voice_lock", None)
            if verifier is not None and not verifier.has_voiceprint():
                return ASK_ON_NO_PRINT
            return ASK_ON
        wanted = request == "on"
        if wanted == current:
            return ALREADY_ON if wanted else ALREADY_OFF
        policy.guest_mode = wanted
        if not wanted and hasattr(brain, "guest_history"):
            brain.guest_history.clear()
        log.info("Guest mode is now %s until restart", "on" if wanted else "off")
        return GUEST_ON if wanted else GUEST_OFF
