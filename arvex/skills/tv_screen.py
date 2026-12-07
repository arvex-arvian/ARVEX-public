"""Alerts on the TV by voice (#84), answered by ARVEX itself with no call to Claude.

"Which screen is the TV?", "show / stop showing alerts on the TV", "keep the TV private" / "show alert text on the
TV", "what was that alert?", and "OK" / "dismiss" while a card is up. "The TV is screen 3" is face_screen's (#82),
and "I've seen it" (an urgent card) is the alerts skill's. The switches last for this session only.

"OK" and "dismiss" are taken only inside the dismiss window (a card from the last 20 s, or an urgent one), so a
plain "OK" in conversation still goes to Claude. Dismissing says nothing: the card just goes.
"""

from __future__ import annotations

import re

from ..tvboard import TvBoard, board_of
from . import Skill, SkillContext, strip_fillers

SAID_ON = "Alerts on the TV."
SAID_OFF = "No more alerts on the TV."
SAID_ALREADY_ON = "They're already on."
SAID_ALREADY_OFF = "They're already off."
SAID_PRIVATE = "TV's private now."
SAID_TEXT = "Alert text is back on the TV."
SAID_NO_TV = "I don't know yet. Say 'the TV is screen' and its number."
SAID_NO_ALERT = "No alerts yet today."
SAID_NO_BOARD = "I can't show alerts on the TV right now."

_TV = r"(?:the |my )?(?:tv|t v|telly|television)(?: screen)?"
_ALERTS = r"(?:the |my )?alerts?"
_WHICH = re.compile(rf"(?:which|what) (?:screen|display|monitor) is {_TV}|which one is {_TV}")
_ON = re.compile(rf"(?:show|put) {_ALERTS} on {_TV}|(?:turn|switch) on {_ALERTS} on {_TV}")
_OFF = re.compile(rf"(?:stop|quit) (?:showing|putting) {_ALERTS} on {_TV}|(?:hide|no more) {_ALERTS} on {_TV}"
                  rf"|(?:turn|switch) off {_ALERTS} on {_TV}")
_PRIVATE = re.compile(rf"(?:keep|make) {_TV} private")
_TEXT = re.compile(rf"show (?:the )?alert text on {_TV}")
_LAST = re.compile(r"what was (?:that|the last) alert|what did (?:that|the last) alert say"
                   r"|read (?:me )?(?:that|the last) alert")
_DISMISS = re.compile(r"ok|okay|dismiss|dismiss (?:the |that )?(?:alert|card)")


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", ""), ("can you", "could you", "will you", "would you", "now"))


class TvScreenSkill(Skill):
    name = "tv_screen"

    def __init__(self) -> None:
        self._ctx: SkillContext | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        return True

    def _board(self, ctx: SkillContext | None) -> TvBoard | None:
        return board_of(ctx.notifier) if ctx is not None else None

    def match(self, text: str) -> str | None:
        t = _plain(text)
        for request, pattern in (("which", _WHICH), ("on", _ON), ("off", _OFF), ("private", _PRIVATE),
                                 ("text", _TEXT), ("last", _LAST)):
            if pattern.fullmatch(t):
                return request
        if _DISMISS.fullmatch(t):
            board = self._board(self._ctx)
            if board is not None and board.dismissable():  # outside the window "OK" goes to Claude
                return "dismiss"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        board = self._board(ctx)
        if board is None:
            return SAID_NO_TV if request == "which" else SAID_NO_BOARD
        if request == "which":
            await board.refresh(force=True)
            return SAID_NO_TV if board.tv is None else f"The TV is screen {board.tv}."
        if request in ("on", "off"):
            wanted = request == "on"
            if board.on == wanted:
                return SAID_ALREADY_ON if wanted else SAID_ALREADY_OFF
            await board.set_on(wanted)
            return SAID_ON if wanted else SAID_OFF
        if request == "private":
            board.private_forced = True
            await board.privacy_changed()  # the cards already up lose their text too
            return SAID_PRIVATE
        if request == "text":
            board.private_forced = False
            await board.privacy_changed()
            return SAID_TEXT
        if request == "last":
            return board.last() or SAID_NO_ALERT
        await board.dismiss()
        return ""
