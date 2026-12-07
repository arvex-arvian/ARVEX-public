"""Urgent alerts by voice: "I've seen it" / "stop the alert" stops the repeats, "send me a test alert" tries ntfy.

Local only: no Claude call. The test alert goes through the notifier, so quiet hours and the
hourly ntfy limit still apply.
"""

from __future__ import annotations

import re

from ..notify.notifier import DRY_RUN, EMPTY, FAILED, HELD, LIMITED, NOT_CONFIGURED, SENT
from ..tvboard import board_of
from . import Skill, SkillContext

CANCELLED = "Alert cancelled."
NONE_ACTIVE = "No alerts are going."
TEST_TEXT = "Test alert from ARVEX. ntfy is working."
SAID = {
    SENT: "Test alert sent.",
    DRY_RUN: "Test alert sent.",
    NOT_CONFIGURED: "ntfy isn't set up yet.",
    FAILED: "I couldn't reach ntfy.",
    LIMITED: "I've sent a lot already, so I didn't send that one.",
    HELD: "It's quiet hours, so I'll send that when they end.",
    EMPTY: "ntfy isn't set up yet.",
}

_LEAD = r"(?:(?:hey |ok |okay )?arvex[, ]+)?(?:(?:please|can you|could you|will you|would you) )*"
_SEEN = re.compile(
    rf"{_LEAD}(?:i(?:'ve| have) seen (?:it|that|the alerts?)|"
    rf"(?:stop|cancel|silence) (?:the |that |this )?alerts?)(?: please)?[.!]?", re.I)
_TEST = re.compile(rf"{_LEAD}send me a test alert(?: please)?[.!]?", re.I)


class AlertsSkill(Skill):
    name = "alerts"

    def match(self, text: str) -> str | None:
        text = text.strip()
        if _SEEN.fullmatch(text):
            return "seen"
        if _TEST.fullmatch(text):
            return "test"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        notifier = ctx.notifier
        if notifier is None:
            return NONE_ACTIVE if request == "seen" else SAID[NOT_CONFIGURED]
        if request == "seen":
            board = board_of(notifier)
            took_card = board is not None and await board.dismiss(urgent_only=True)  # the urgent card on the TV
            return CANCELLED if notifier.cancel_urgent("voice") or took_card else NONE_ACTIVE
        outcome = await notifier.send_to("ntfy", TEST_TEXT)  # counts against the 10-an-hour message budget
        return SAID.get(outcome, SAID[FAILED])
