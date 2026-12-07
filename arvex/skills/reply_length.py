"""Set how much ARVEX says by voice (#795): "be brief", "you can say more", "talk normally".

The level lives in `arvex.reply_length` and is kept across restarts; `Brain.system` swaps the
"Keep replies short" line for it. Whole commands only and no Claude call: "be brief in the email" or
"say more about that" are requests for this one answer, so they go to Claude as usual. A guest voice
never reaches this skill (`guest_ok` is False), so only the owner changes it.
"""

from __future__ import annotations

import logging
import re

from ..intent import Target
from ..reply_length import BRIEF, MORE, NORMAL, ReplyLength, current
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAID_SET = {BRIEF: "Brief it is.", MORE: "I'll say a little more.", NORMAL: "Back to normal."}
SAID_ALREADY = {BRIEF: "I'm already keeping it brief.", MORE: "I'm already saying a little more.",
                NORMAL: "I'm already talking normally."}
SAID_STATUS = {BRIEF: "I'm keeping it brief.", MORE: "I'm saying a little more, up to five sentences.",
               NORMAL: "I'm talking normally, one to three sentences."}
SAID_NOT_SAVED = ", but I couldn't save it, so it'll reset when I restart."

_MAX_WORDS = 8
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_TAIL = re.compile(r"(?:\s+(?:please|from now on))+$")
_ANSWERS = r"(?:answers|replies)"
_SET = {
    BRIEF: re.compile(rf"^(?:be brief|keep (?:your )?{_ANSWERS} (?:short|brief)|(?:shorter|short|brief) {_ANSWERS})$"),
    MORE: re.compile(rf"^(?:you can (?:say|talk) more|(?:longer|more detailed) {_ANSWERS})$"),
    NORMAL: re.compile(rf"^(?:talk normally|(?:back to )?normal (?:length )?{_ANSWERS})$"),
}
# "give me more detail" alone is about this answer only; with "from now on" it sets the level.
_MORE_FROM_NOW = re.compile(r"^give me more details? from now on(?: please)?$")
_STATUS = re.compile(rf"^(?:how much are you saying|how long are your {_ANSWERS}|(?:what is|whats) your"
                     r" (?:answer|reply) length|are you keeping it brief)$")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


def reply_length_command(text: str) -> str | None:
    """"brief", "more" or "normal" to set the level, "status" to say it, None otherwise."""
    t = _plain(text)
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    if _STATUS.match(t):
        return "status"
    if _MORE_FROM_NOW.match(t):
        return MORE
    t = _TAIL.sub("", t)
    for level, pattern in _SET.items():
        if pattern.match(t):
            return level
    return None


class ReplyLengthSkill(Skill):
    name = "reply_length"
    targets = (
        Target("reply_brief", "From now on keep spoken answers to one sentence.",
               ("be brief", "keep it short", "shorter answers", "keep your answers short", "keep your replies short",
                "less talking", "say less", "talk less", "keep it brief", "short replies"),
               phrase="be brief"),
        Target("reply_more", "From now on give longer spoken answers, up to five sentences.",
               ("you can say more", "longer answers", "talk more", "more detailed answers", "say more from now on",
                "give longer replies", "be more detailed"),
               phrase="you can say more"),
        Target("reply_normal", "Spoken answers back to the normal length.",
               ("talk normally", "normal answers", "back to normal answers", "normal length replies",
                "answer normally", "speak normally", "normal replies"),
               phrase="talk normally"),
    )

    def __init__(self, setting: ReplyLength | None = None) -> None:
        self.setting = setting

    def setup(self, ctx: SkillContext) -> bool:
        if self.setting is None:
            self.setting = current()  # loaded at start, so a broken file is logged once here
        return True

    def match(self, text: str) -> str | None:
        return reply_length_command(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "status":
            return SAID_STATUS[self.setting.level]
        changed, saved = self.setting.set(request)
        if not changed:
            return SAID_ALREADY[request]
        log.info("Reply length %s", request)
        return SAID_SET[request] if saved else SAID_SET[request].rstrip(".") + SAID_NOT_SAVED
