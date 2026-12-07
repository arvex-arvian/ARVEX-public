"""Message Dilshan's phone: "message me ...", "text me ...", "send me a test message".

It goes to Telegram when that is set up, otherwise to the ntfy topic. Telegram only ever reaches the chat in
TELEGRAM_CHAT_ID. On public ntfy.sh anyone who knows the topic name can read it, so only a long random topic
keeps messages private. ARVEX never reads either, so nobody can write back. The send goes through the notifier, so
quiet hours and the 10-an-hour limit still apply (ntfy messages have their own, apart from urgent alerts).
"""

from __future__ import annotations

import logging
import re

from ..notify.notifier import DRY_RUN, EMPTY, FAILED, HELD, LIMITED, MAX_TEXT, NOT_CONFIGURED, SENT
from ..tools import Tier, Tool, ToolContext, ToolResult
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAID = {
    SENT: "Sent to your phone.",
    DRY_RUN: "Dry run: I would have sent that, but nothing left the PC.",
    NOT_CONFIGURED: "I can't reach your phone yet. Set up Telegram (bot token and chat id) or an ntfy topic in .env.",
    FAILED: "I couldn't reach your phone.",
    LIMITED: "I've sent a lot already, so I didn't send that one.",
    HELD: "It's quiet hours, so I'll send that when they end.",
    EMPTY: "What should I send?",
}
SAID_NOTHING_TO_SEND = "I haven't said anything yet that I could send."
TEST_TEXT = "Test message from ARVEX. Your phone is working."
MAX_REQUEST = 600  # a longer sentence is a question for Claude, not a command

_LEAD = r"(?:(?:hey |ok |okay )?arvex[, ]+)?(?:(?:please|can you|could you|will you|would you) )*"
_TEST = re.compile(rf"{_LEAD}send me a test (?:message|text)(?: please)?[.!]?", re.I)
_LAST = re.compile(rf"{_LEAD}send (?:that|this|it) to my phone(?: please)?[.!]?", re.I)
_MESSAGE = re.compile(
    rf"{_LEAD}(?:message|text) me(?:\s*[:,]\s*|\s+that\s+|\s+to say\s+|\s+saying\s+|\s+)(.+)", re.I | re.S)
_EVENT = re.compile(r"(?:when|whenever|if|once|after|as soon as|every)\b", re.I)  # triggers are a later ticket


def _channel(notifier) -> str:
    """Telegram if it is set up, otherwise ntfy (which says not set up if it isn't either)."""
    telegram = notifier.channels.get("telegram") if notifier is not None else None
    return "telegram" if telegram is not None and telegram.configured else "ntfy"


async def send_message(notifier, text: str) -> tuple[str, bool]:
    """(what ARVEX says, whether it worked). The words never include the token or the text sent."""
    if notifier is None:
        return SAID[NOT_CONFIGURED], False
    outcome = await notifier.send_to(_channel(notifier), text)
    return SAID.get(outcome, SAID[FAILED]), outcome in (SENT, DRY_RUN, HELD)


class MessageMeTool(Tool):
    name = "message_me"
    description = (
        "Send a short text message to the owner's own phone (Telegram, or ntfy if Telegram is not set up). "
        "Use it when the owner asks to be messaged or texted something. "
        "It goes only to the owner's own Telegram chat or ntfy topic. Send only the words "
        f"the owner asked for, up to {MAX_TEXT} characters: no transcripts, memories or file contents."
    )
    input_schema = {"type": "object", "properties": {
        "text": {"type": "string", "description": "The message, short and plain."}}, "required": ["text"]}
    tier = Tier.SAFE  # it can only reach the owner's chat
    untrusted = False  # the result is one of our own fixed sentences
    timeout = 15.0

    def __init__(self, skill_ctx: SkillContext) -> None:
        self._skill_ctx = skill_ctx

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        text = args.get("text")
        if not isinstance(text, str) or not text.strip():
            return ToolResult(SAID[EMPTY], ok=False)
        said, ok = await send_message(self._skill_ctx.notifier, text)
        return ToolResult(said, ok=ok)


class MessageMeSkill(Skill):
    name = "message_me"

    def __init__(self) -> None:
        self._ctx: SkillContext | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        return True

    def tools(self) -> list[Tool]:
        return [MessageMeTool(self._ctx or SkillContext())]

    def match(self, text: str) -> str | None:
        text = text.strip()
        if len(text) > MAX_REQUEST:
            return None
        if _TEST.fullmatch(text):
            return TEST_TEXT
        if _LAST.fullmatch(text):
            return ""
        found = _MESSAGE.fullmatch(text)
        if found:
            body = found.group(1).strip()
            if body and not _EVENT.match(body):
                return body
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        text = request or _last_reply(ctx)  # "" means "send what you just said"
        if not text:
            return SAID_NOTHING_TO_SEND
        said, _ = await send_message(ctx.notifier, text)
        return said


def _last_reply(ctx: SkillContext) -> str:
    """What ARVEX last said, from the brain's history; "" if there is none."""
    history = getattr(getattr(ctx.assistant, "brain", None), "history", None) or []
    for message in reversed(history):
        if message.get("role") == "assistant" and isinstance(message.get("content"), str):
            return message["content"]
    return ""
