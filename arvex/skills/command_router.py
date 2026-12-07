"""Turn the command router's Claude pass on or off by voice (#926): "stop guessing commands", "guess my commands
again", "are you guessing commands?".

Off keeps the local pass (close wordings still work, nothing leaves the PC for them); only the quick Claude Haiku
guess for loose wordings stops. The choice is saved in data/command_router.json, so it lasts across restarts.
Turning the guessing back on sends short command-like wordings to Claude again, so it is CONFIRM: only Dilshan's
voice may do it. `ARVEX_COMMAND_ROUTER=off` in .env turns the whole router off, and then this says so.
"""

from __future__ import annotations

import logging
import re

from ..intent import RouterSetting, current
from ..tools import Tier
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAID_OFF = "Done. I'll stop guessing loose wordings. Close matches still work."
SAID_ON = "Done. I'll guess loose wordings of my commands again."
SAID_ALREADY_OFF = "I'm not guessing commands at the moment."
SAID_ALREADY_ON = "I'm already guessing loose wordings of my commands."
SAID_STATUS_ON = "Yes. When I don't know the wording, I make a quick guess at which command you meant."
SAID_STATUS_OFF = "No. I only act on close wordings of my commands."
SAID_DISABLED = "Command guessing is switched off in my settings file, so I only act on exact commands."
SAID_NOT_SAVED = ", but I couldn't save it, so it'll reset when I restart."

_MAX_WORDS = 8
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_TAIL = re.compile(r"(?:\s+(?:please|sir|now))+$")
_PATTERNS = (
    ("off", re.compile(r"(?:stop|quit|no more) guessing(?: my)? commands"
                       r"|(?:dont|do not) guess(?: my)? commands|command guessing off|turn off command guessing")),
    ("on", re.compile(r"(?:guess|start guessing)(?: my)? commands(?: again)?|command guessing on"
                      r"|turn on command guessing")),
    ("status", re.compile(r"are you guessing(?: my)? commands")),
)


def router_command(text: str) -> str | None:
    """"on", "off" or "status" for a whole command, else None."""
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    t = _TAIL.sub("", _LEAD.sub("", t))
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    for request, pattern in _PATTERNS:
        if pattern.fullmatch(t):
            return request
    return None


class CommandRouterSkill(Skill):
    name = "command_router"

    def __init__(self, setting: RouterSetting | None = None) -> None:
        self.setting = setting

    def setup(self, ctx: SkillContext) -> bool:
        if self.setting is None:
            self.setting = current()  # loaded at start, so a broken file is logged once here
        return True

    def match(self, text: str) -> str | None:
        return router_command(text)

    def tier_for(self, request: str) -> Tier:
        return Tier.CONFIRM if request == "on" else Tier.SAFE  # on sends wordings to Claude again

    async def run(self, ctx: SkillContext, request: str) -> str:
        setting = self.setting
        if not setting.enabled:
            return SAID_DISABLED
        if request == "status":
            return SAID_STATUS_ON if setting.haiku else SAID_STATUS_OFF
        wanted = request == "on"
        changed, saved = setting.set_haiku(wanted)
        if not changed:
            return SAID_ALREADY_ON if wanted else SAID_ALREADY_OFF
        log.info("Command router: Haiku pass %s", request)
        said = SAID_ON if wanted else SAID_OFF
        return said if saved else said.split(".")[0] + SAID_NOT_SAVED
