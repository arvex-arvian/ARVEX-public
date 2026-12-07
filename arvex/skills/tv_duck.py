"""Turn the show down while we talk, by voice (#85).

"Stop lowering the sound when I talk" and "lower the sound when I talk" switch it off and on, and "are you
lowering the sound?" says which. The choice is saved in `tv_duck.json` next to `arvex.db` and wins over
`ARVEX_TV_DUCK`. The ducking itself is `arvex.tvduck.TvDuck`, run by `Assistant.run` around each spoken turn
(it has to sit around the listen, so it can't be a skill); these commands never call Claude.

A phrase needs a sound word and a "when I talk" clause, so "turn the sound down" stays a plain volume request.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..tvduck import DEFAULT_PERCENT, SAVED_FILE, TvDuck, make_volumes
from . import Skill, SkillContext, env_bool, env_int

log = logging.getLogger(__name__)

SAID_ON = "Done. I'll turn the sound down while we talk, then put it back."
SAID_OFF = "Done. I'll leave the sound alone when you talk to me."
SAID_ALREADY_ON = "I already do. The sound goes down while we talk."
SAID_ALREADY_OFF = "I already leave the sound alone."
SAID_ASK_ON = "Yes. The sound goes down while we talk and comes back after."
SAID_ASK_OFF = "No, I leave it alone. Say lower the sound when I talk to switch it on."

_MAX_WORDS = 12  # a longer sentence is a question for Claude, not a command
_LEADING = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_S = r"(?:(?:the|my) )?(?:sound|volume|tv|telly|show|film|music)"
_DOWN = rf"(?:lower(?:ing)?|duck(?:ing)?) {_S}(?: down)?|turn(?:ing)? (?:down {_S}|{_S} down)"
_TALK = re.compile(r" (?:when|while) (?:i (?:talk|speak|am talking)(?: to (?:you|arvex))?|we (?:talk|speak|are talking)"
                   r"|i say (?:arvex|arvix|arvis))$")
_OFF = re.compile(rf"^(?:stop (?:{_DOWN})|(?:dont|do not|never) (?:{_DOWN})|leave {_S} alone|keep {_S} up)$")
_ON = re.compile(rf"^(?:start )?(?:{_DOWN})$")
_ASK = re.compile(rf"^(?:are|do) you (?:{_DOWN})$|^is (?:lowering|ducking) {_S} on$")
_ASK_ALONE = re.compile(rf"^are you (?:lowering|ducking) {_S}(?: down)?$|^is (?:lowering|ducking) {_S} on$")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEADING.sub("", t)


def tv_duck_command(text: str) -> str | None:
    """"on", "off" or "ask"; None if `text` isn't one of these commands (a plain volume request isn't)."""
    t = _plain(text)
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    if _ASK_ALONE.match(t):
        return "ask"
    talk = _TALK.search(t)
    if talk is None:
        return None
    head = t[:talk.start()]
    if _ASK.match(head):
        return "ask"
    if _OFF.match(head):  # before on: "dont turn the sound down" holds "turn the sound down"
        return "off"
    if _ON.match(head):
        return "on"
    return None


class TvDuckSkill(Skill):
    name = "tv_duck"

    def __init__(self, duck: TvDuck | None = None) -> None:
        self.duck = duck  # Assistant finds it here, as it finds heard_check's setting

    def setup(self, ctx: SkillContext) -> bool:
        if self.duck is None:
            try:
                percent = env_int("ARVEX_TV_DUCK_PERCENT", DEFAULT_PERCENT)
            except ValueError:
                log.warning("ARVEX_TV_DUCK_PERCENT isn't a whole number; using %d.", DEFAULT_PERCENT)
                percent = DEFAULT_PERCENT
            db_path = getattr(ctx.settings, "db_path", None)
            saved = Path(db_path).parent / SAVED_FILE if db_path else None
            self.duck = TvDuck(make_volumes(), None, saved, env_bool("ARVEX_TV_DUCK", True), percent)
        return True

    def match(self, text: str) -> str | None:
        return tv_duck_command(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        duck = self.duck
        log.info("Sound-lowering command: %s", request)
        if request == "ask":
            return SAID_ASK_ON if duck.on else SAID_ASK_OFF
        on = request == "on"
        changed = await asyncio.to_thread(duck.set_on, on)  # waits for a duck or restore still running
        self_state = getattr(ctx.assistant, "self_state", None)
        if self_state is not None:
            self_state.tv_duck = duck.on
        if changed:
            return SAID_ON if on else SAID_OFF
        return SAID_ALREADY_ON if on else SAID_ALREADY_OFF
