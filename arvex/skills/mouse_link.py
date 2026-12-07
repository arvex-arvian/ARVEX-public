"""Mouse link: "is the mouse linked?" answered locally from Mouse Without Borders' two ports (#1875).

Read-only and instant, no Claude call. The readings are in `arvex/mouse_link.py`.
"""

from __future__ import annotations

import asyncio
import re

from .. import mouse_link
from . import Skill, SkillContext, strip_fillers

_ASK = re.compile(
    r"is (?:the |my )?(?:shared )?mouse (?:linked|connected|sharing working|working)"
    r"|is (?:the )?mouse sharing (?:linked|connected|working)"
    r"|is mouse without borders (?:linked|connected|working)"
    r"|check (?:the |my )?mouse link")


class MouseLinkSkill(Skill):
    name = "mouse_link"

    def __init__(self) -> None:
        self.read = mouse_link.read_local  # a test swaps in a fake reader

    def match(self, text: str) -> str | None:
        t = strip_fillers(text.replace("'", ""), ("can you", "could you"))
        return "ask" if _ASK.fullmatch(t) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        states = await asyncio.to_thread(mouse_link.read_states, self.read)
        return mouse_link.say(states)
