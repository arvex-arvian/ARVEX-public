"""Switch ARVEX's language by voice (#67): "speak Sinhala", "switch to English", "auto language".

The value lives in `arvex.language` and is kept across restarts. Whole commands only and no Claude
call: "translate this to Sinhala" or "what is English for kalaya" are questions, so they go to Claude
as usual. Only the setting changes for now; Sinhala speech and the Sinhala voice come later. A guest
voice never reaches this skill (`guest_ok` is False), so only the owner changes it.
"""

from __future__ import annotations

import logging
import re

from ..language import AUTO, EN, SI, Language, current
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAID_SET = {
    SI: "Sinhala it is. I will speak it as soon as my Sinhala voice is ready.",
    EN: "Back to English.",
    AUTO: "I will follow whichever language you use.",
}
SAID_ALREADY = {SI: "Already on Sinhala.", EN: "Already on English.", AUTO: "Already on auto."}
SAID_STATUS = {
    SI: "I'm on Sinhala, but I speak English until my Sinhala voice is ready.",
    EN: "I'm on English.",
    AUTO: "I'm on auto: I follow whichever language you use.",
}
SAID_NOT_SAVED = "Switched, but only until I restart."

_MAX_WORDS = 8
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_TAIL = re.compile(r"(?:\s+(?:please|now|from now on))+$")
_SWITCH = r"(?:speak|speak in|talk in|use|switch to|switch back to|change to|go back to|back to)"
_NAMES = {SI: r"(?:sinhala|sinhalese)", EN: r"english"}
_SET = {
    **{value: re.compile(rf"^(?:{_SWITCH} {name}|{name} mode)$") for value, name in _NAMES.items()},
    AUTO: re.compile(r"^(?:(?:switch to )?auto(?:matic)? language|language auto|pick the language automatically"
                     r"|detect my language)$"),
}
_STATUS = re.compile(r"^(?:what|which) language are you (?:on|using|in|speaking)$")
# "can you speak Sinhala?" asks what ARVEX can do; it is not a switch.
_ASKS = re.compile(r"\b(?:can|do) you (?:speak|talk|use)\b")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


def language_command(text: str) -> str | None:
    """"en", "si" or "auto" to set the language, "status" to say it, None otherwise."""
    if _ASKS.search(text.lower()):
        return None
    t = _plain(text)
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    if _STATUS.match(t):
        return "status"
    t = _TAIL.sub("", t)
    for value, pattern in _SET.items():
        if pattern.match(t):
            return value
    return None


class LanguageSkill(Skill):
    name = "language"

    def __init__(self, setting: Language | None = None) -> None:
        self.setting = setting

    def setup(self, ctx: SkillContext) -> bool:
        if self.setting is None:
            self.setting = current()  # loaded at start, so a bad env or file value is logged once here
        return True

    def match(self, text: str) -> str | None:
        return language_command(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "status":
            return SAID_STATUS[self.setting.value]
        changed, saved = self.setting.set(request)
        if not changed:
            return SAID_ALREADY[request]
        log.info("Language %s", request)
        return SAID_SET[request] if saved else SAID_NOT_SAVED
