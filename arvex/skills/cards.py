"""Hide the list card on the face by voice (#625): "hide the list", "close the card", "clear the screen".
The same words also hide the call card (#1358, arvex/skills/call_card.py).
"Hide the chart" and "close the chart" take away the reply speed chart (#788), which is a list card too.

The card shows a list ARVEX has just read out ("the rest are on screen"). It also hides by itself, after about
12 s, on the next turn and on Esc, so this is only the spoken way. Answered here with no Claude call.
"Hide that", "put that away" and "close that" are ours only while the card is up.
"""

from __future__ import annotations

import re

from . import Skill, SkillContext

SAID_DONE = "Done."
SAID_NOTHING = "Nothing's on screen."

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")
_ALWAYS = re.compile(r"(?:hide|close) (?:the list|the card|the chart)|clear the screen")  # chart: reply speed (#788)
# Vague ones other screens (the shop covers, memory page) and Claude ("close that" app) need, so only with a card up.
_WHILE_SHOWN = re.compile(r"hide that|put that away|close (?:that|this)")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    return " ".join(_FILLER.sub(" ", t).split())


class CardsSkill(Skill):
    name = "cards"
    guest_ok = True  # taking something off the screen is harmless

    def __init__(self) -> None:
        self._hub = None

    def setup(self, ctx: SkillContext) -> bool:
        self._hub = ctx.hub
        return True

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _ALWAYS.fullmatch(t):
            return "hide"
        if _WHILE_SHOWN.fullmatch(t) and getattr(self._hub, "list_view", False):
            return "hide"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        hub = ctx.hub or self._hub
        if hub is None:
            return SAID_NOTHING
        showing = getattr(hub, "list_view", False)
        await hub.hide_list()  # also with no card: a face that reloaded or reconnected may still hold one
        if getattr(hub, "call_shown", None):
            showing = True
            await hub.hide_call()
        return SAID_DONE if showing else SAID_NOTHING
