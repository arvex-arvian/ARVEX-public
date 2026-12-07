"""Tune the "Did you mean ...?" check by voice (#680).

"Check with me more often" and "less often" move how sure ARVEX must be before it acts without
asking; "stop checking what I said" and "start checking again" switch the check off and on. The
setting is saved in `heard_check.json` next to `arvex.db`. `ARVEX_STT_MIN_CONFIDENCE=0` is a hard
off that wins over the saved file. The check itself is `Assistant._check_heard` (it has to sit
before routing, so it can't be a skill); these commands never call Claude.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from ..heard import DEFAULT_MIN_CONFIDENCE, SAVED_FILE, CheckSetting
from . import Skill, SkillContext, env_float

log = logging.getLogger(__name__)

SAID_MORE = "I'll check with you more often."
SAID_LESS = "I'll check with you less often."
SAID_OFF = "Right. I'll stop checking what I heard."
SAID_ON = "Checking again. I'll ask when I'm not sure."
SAID_MOST = "I'm already checking as often as I can."
SAID_LEAST = "That's as rarely as I'll check, sir. Say stop checking to turn it off."
SAID_ALREADY_OFF = "I'm not checking at the moment."
SAID_ALREADY_ON = "I'm already checking."
SAID_MORE_WHILE_OFF = "Checking is off. Say start checking again first."
SAID_ENV_OFF = "Checking is switched off in the settings."

_MAX_WORDS = 10  # a longer sentence is a question for Claude, not a command
_QUESTION_STARTS = ("why", "what", "how", "when", "who", "which", "where", "is ", "are ", "does ", "did ", "do ")
_LEADING = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_PATTERNS = (
    ("more", re.compile(r"\b(?:check|ask|double check) (?:with )?me more (?:often|carefully)\b"
                        r"|\bbe more careful with what i (?:say|said)\b")),
    ("less", re.compile(r"\b(?:check|ask) (?:with )?me less often\b|\bdont check with me so much\b"
                        r"|\bstop asking so often\b")),
    ("off", re.compile(r"\bstop checking what i (?:said|say)\b|\bstop asking did you mean\b"
                       r"|\bturn off the did you mean check\b")),
    ("on", re.compile(r"\bstart checking again\b|\bstart checking what i (?:said|say) again\b"
                      r"|\bturn the did you mean check back on\b")),
)


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split())
    return _LEADING.sub("", t)


def heard_check_command(text: str) -> str | None:
    """"more", "less", "off" or "on"; None if `text` isn't one of the check commands."""
    t = _plain(text)
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    for request, pattern in _PATTERNS:
        if pattern.search(t):
            return request
    return None


class HeardCheckSkill(Skill):
    name = "heard_check"

    def __init__(self, setting: CheckSetting | None = None) -> None:
        self.setting = setting

    def setup(self, ctx: SkillContext) -> bool:
        if self.setting is None:
            minimum = env_float("ARVEX_STT_MIN_CONFIDENCE", DEFAULT_MIN_CONFIDENCE)
            db_path = getattr(ctx.settings, "db_path", None)
            saved = Path(db_path).parent / SAVED_FILE if db_path else None
            self.setting = CheckSetting(saved, default=minimum if minimum > 0 else DEFAULT_MIN_CONFIDENCE,
                                        env_off=minimum <= 0)
        return True

    def match(self, text: str) -> str | None:
        return heard_check_command(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        setting = self.setting
        log.info("Heard check command: %s", request)
        if setting.env_off:
            return SAID_ENV_OFF
        if request == "on":
            return SAID_ON if setting.set_on(True) else SAID_ALREADY_ON
        if request == "off":
            return SAID_OFF if setting.set_on(False) else SAID_ALREADY_OFF
        if not setting.on:
            return SAID_MORE_WHILE_OFF
        if request == "more":
            return SAID_MORE if setting.more() is not None else SAID_MOST
        return SAID_LESS if setting.less() is not None else SAID_LEAST
