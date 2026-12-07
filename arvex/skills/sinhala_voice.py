"""Answers "which voice do you use for Sinhala?" itself, with no call to Claude (#70)."""

from __future__ import annotations

from ..tts import which_sinhala
from . import Skill, SkillContext, strip_fillers

MAX_WORDS = 8  # longer sentences are real questions for Claude


class SinhalaVoiceSkill(Skill):
    name = "sinhala_voice"
    guest_ok = True  # only names a voice: harmless and private

    def match(self, text: str) -> str | None:
        words = strip_fillers(text).split()
        if not words or len(words) > MAX_WORDS or words[0] not in ("which", "what", "whats"):
            return None
        return "which" if "voice" in words and "sinhala" in words else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        sinhala = getattr(getattr(ctx.assistant, "synthesizer", None), "sinhala", None)
        return which_sinhala(getattr(sinhala, "voice", None))
