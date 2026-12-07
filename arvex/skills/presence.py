"""'Am I away?' / 'where will alerts go?', answered by ARVEX itself with no call to Claude."""

from __future__ import annotations

import re

from ..notify.presence import Presence
from . import Skill, SkillContext, strip_fillers

_ASK = re.compile(
    r"am i (?:away|at the pc|at my pc|at my desk|here)"
    r"|where (?:will|would|do) (?:my )?(?:alerts?|notifications?) go"
)
_EXTRA = ("can you", "could you", "tell me", "right now", "now")


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


class PresenceSkill(Skill):
    name = "presence"

    def __init__(self, presence: Presence | None = None) -> None:
        self.presence = presence
        self.window = 300.0

    def setup(self, ctx: SkillContext) -> bool:
        if ctx.settings is not None:
            self.window = ctx.settings.presence_minutes * 60.0
        return True

    def match(self, text: str) -> str | None:
        return "away" if _ASK.fullmatch(_plain(text)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        presence = self.presence
        if presence is None:
            heard = ctx.assistant.seconds_since_heard if ctx.assistant is not None else (lambda: None)
            presence = self.presence = Presence(heard)
        has_phone = self._has_phone(ctx)
        if presence.locked():
            if has_phone:
                return "The screen's locked, so alerts go to your phone."
            return "The screen's locked. No phone is set up, so alerts wait on the screen."
        if presence.at_pc(self.window):
            return "You're at the PC, so I'll tell you out loud."
        if has_phone:
            return "You seem to be away, so alerts go to your phone."
        return "You seem to be away. No phone is set up, so alerts wait on the screen."

    @staticmethod
    def _has_phone(ctx: SkillContext) -> bool:
        channels = getattr(ctx.notifier, "channels", None) or {}
        return any(getattr(channels.get(name), "configured", False) for name in ("telegram", "ntfy"))
