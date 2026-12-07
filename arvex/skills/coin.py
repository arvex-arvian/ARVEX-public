"""Flip a coin or roll a die, answered by ARVEX itself with no call to Claude.

Also the smallest example of a skill: copy this file to start a new voice command.
"""

from __future__ import annotations

import random
import re

from . import Skill, SkillContext, strip_fillers

_FLIP = re.compile(r"(?:flip|toss) (?:a )?coin")
_ROLL = re.compile(r"roll (?:a |the )?(?:die|dice)")
_EXTRA = ("can you", "could you", "will you", "would you", "for me", "now")


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


class CoinSkill(Skill):
    name = "coin"
    guest_ok = True  # a coin or a die is harmless, so a guest voice can have one (#132)

    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _FLIP.fullmatch(t):
            return "coin"
        if _ROLL.fullmatch(t):
            return "die"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "coin":
            return f"{self.rng.choice(('Heads', 'Tails'))}."
        return f"You rolled a {self.rng.randint(1, 6)}."
