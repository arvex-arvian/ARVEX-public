"""Voice lock commands: "voice lock status", "voice lock on", "voice lock for everything", "voice lock off".

Anyone can ask for the status or turn the lock up. Turning it down or off needs Dilshan's voice (a real
`match`, not the hotkey). The change lasts until ARVEX restarts: ARVEX_VOICE_LOCK in .env stays the setting.
"""

from __future__ import annotations

import logging
import re

from ..brain import voice_lock_line
from ..tools.policy import LOCK_RANK
from . import Skill, SkillContext

log = logging.getLogger(__name__)

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now)\b")
_STATUS = re.compile(r"voice lock status|(?:is|whats|what is) the voice lock on|is voice lock on")
_SETTERS = (
    ("all", re.compile(r"voice lock for everything|full voice lock|lock everything to my voice")),
    ("actions", re.compile(r"voice lock (?:just )?for actions(?: only)?|lock actions to my voice|voice lock on"
                           r"|turn (?:the )?voice lock on|turn on (?:the )?voice lock")),
    ("off", re.compile(r"voice lock off|turn (?:the )?voice lock off|turn off (?:the )?voice lock"
                       r"|disable (?:the )?voice lock")),
)

STATUS = {
    "off": "Voice lock is off. Anyone can ask me to do things.",
    "actions": "Voice lock is on for actions. Anyone can chat, only you can run things.",
    "all": "Voice lock is on for everything. Others can chat, but only you can use my tools.",
}
NO_PRINT_STATUS = " There's no voiceprint saved yet, so right now it can only refuse."
ALREADY = {"off": "Voice lock is already off.", "actions": "Voice lock is already on for actions.",
           "all": "Voice lock is already on for everything."}
CHANGED = {
    "off": "Voice lock is off until I restart.",
    "actions": "Voice lock is on for actions until I restart.",
    "all": "Voice lock is on for everything until I restart.",
}
LOWERED_ACTIONS = "Voice lock is back to actions only, until I restart."


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    return " ".join(_FILLER.sub(" ", t).split())


class VoiceLockSkill(Skill):
    name = "voice_lock"
    needs_speaker = True  # lowering the lock needs a voice match

    def match(self, text: str) -> tuple[str, str] | None:
        t = _plain(text)
        if _STATUS.fullmatch(t):
            return ("status", "")
        for mode, pattern in _SETTERS:
            if pattern.fullmatch(t):
                return ("set", mode)
        return None

    async def run(self, ctx: SkillContext, request: tuple[str, str]) -> str:
        assistant = ctx.assistant
        policy = getattr(getattr(assistant, "brain", None), "policy", None)
        if policy is None:
            return "Voice lock isn't available right now."
        verifier = getattr(assistant, "voice_lock", None)
        current = policy.voice_lock
        if request[0] == "status":
            line = STATUS[current]
            if current != "off" and verifier is not None and not verifier.has_voiceprint():
                line += NO_PRINT_STATUS
            return line
        target = request[1]
        if target == current:
            return ALREADY[current]
        if LOCK_RANK[target] < LOCK_RANK[current]:  # turning it down: only his voice
            speaker = ctx.speaker
            if speaker is None or speaker.verdict != "match":
                user = getattr(getattr(assistant, "brain", None), "user_name", "Dilshan")
                log.info("Voice lock change refused (%s)", getattr(speaker, "verdict", "unknown"))
                return voice_lock_line(policy, speaker, user, lowering=True)
        policy.voice_lock = target
        log.info("Voice lock is now %s until restart", target)
        if current == "off" and verifier is not None:
            verifier.start_warm_up()  # so the first check isn't spent loading the model
        if target == "actions" and current == "all":
            return LOWERED_ACTIONS
        return CHANGED[target]
