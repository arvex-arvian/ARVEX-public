"""Answers "how do I set up Siri?" with the three steps for the "Hey Siri, ARVEX" Shortcut (#116), and "how do I set
up my shortcuts?" (or automations) with which Shortcuts exist and where their steps are (#16). No Claude.

The Shortcut's recipe is shortcuts/arvex.json; the full guide is docs/IPHONE.md.
"""

from __future__ import annotations

import re

from . import Skill, SkillContext, env_bool

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now|the|a)\b")
_SIRI = re.compile(
    r"(?:how (?:do|can) i |help me |tell me how to )?(?:set ?up|setup|install|add|get) siri(?: shortcut)?"
    r"(?: on (?:my )?(?:iphone|phone))?|siri shortcut"
)
# Bare "shortcuts" on a Windows PC may mean keyboard or desktop ones, so it needs "my", "iphone" or "phone".
_OWNER = r"(?:my (?:iphone |phone )?|(?:iphone|phone) )"
_MORE = re.compile(r"(?:how (?:do|can) i |help me |tell me how to )?(?:set ?up|setup|install|add|get|use) "
                   rf"(?:{_OWNER}?automations|{_OWNER}shortcuts(?: and automations)?)")
SHORTCUTS = ("There are four Shortcuts: ARVEX, to ask anything by voice; ARVEX context, to send me today's calendar; "
             "ARVEX status, to hear if I'm up or paused; and Run ARVEX PC action, to pick a saved phrase. Two "
             "automations use them: when you get home, and when your alarm stops. The steps are in the shortcuts "
             "readme, linked from the iPhone guide.")
STEPS = ("Three steps. One: pair your phone; say \"pair my phone\" here. "
         "Two: on the iPhone, open the ARVEX Shortcut link in the iPhone guide. "
         "Three: paste your token when it asks. Then say \"Hey Siri, ARVEX\".")
PHONE_OFF = ("Phone access is off. Add ARVEX_PHONE=on to the .env file and restart me, "
             "then ask me again how to set up Siri.")
SHORTCUTS_OFF = ("Phone access is off. Add ARVEX_PHONE=on to the .env file and restart me, "
                 "then ask me again how to set up your shortcuts.")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


class SiriSetupSkill(Skill):
    name = "siri_setup"

    def __init__(self) -> None:
        self.phone_on = False

    def setup(self, ctx: SkillContext) -> bool:
        self.phone_on = env_bool("ARVEX_PHONE", False)
        return True  # stays on with the phone off, to say how to turn it on

    def match(self, text: str) -> str | None:
        plain = _plain(text)
        if _SIRI.fullmatch(plain):
            return "steps"
        return "shortcuts" if _MORE.fullmatch(plain) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "shortcuts":
            return SHORTCUTS if self.phone_on else SHORTCUTS_OFF
        return STEPS if self.phone_on else PHONE_OFF
