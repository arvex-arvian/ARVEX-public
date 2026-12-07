"""Chat turns in one Claude call (#1962): a greeting or thanks gets `tool_choice: none`.

The tools and system prompt are still sent, so they stay cached; Claude just can't ask for a tool, so the turn is
one call. The rule is cautious, because a wrong "chat" means ARVEX can't do what was asked: the local-first word
rules (`router.route`, #171) must call it easy, the whole line must be a greeting or thanks (never a question or an
order: "hey, is it going to rain?" keeps its tools), it must not answer a reply that ended in a question
("Shall I...?"), and it must not follow a turn that had tools within FOLLOW_UP_SECONDS ("how about London?").
"""

from __future__ import annotations

import logging
import re

from ..router import route
from .toolset import ALL

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before

FOLLOW_UP_SECONDS = 120.0
NO_TOOLS = {"type": "none"}
# The whole line must be greetings or thanks, plus a few words of address. A question ("is it going to rain?",
# "who won the match?") may need a tool or the web, which a turn with no tool choice can't reach; a reply that
# needs no tool is one call under `auto` anyway (#1969 review).
_GREETING = (r"(?:hi|hello|hey|hiya|morning|evening|good (?:morning|afternoon|evening)|thanks|thank you|cheers"
             r"|how are you(?: doing)?|hows it going|how are things)")
_ADDRESS = r"(?:arvex|there|mate|again|so much|very much|a lot|sir)"
_CHAT = re.compile(rf"{_GREETING}(?: (?:{_GREETING}|{_ADDRESS}))*")
_CLEAN = re.compile(r"[^a-z ]+")


def is_chat(text: str) -> bool:
    """True for text the word rules call easy and that is only a greeting or thanks."""
    plain = " ".join(_CLEAN.sub("", text.lower().replace("’", "").replace("'", "")).split())
    return bool(plain) and route(text).local and _CHAT.fullmatch(plain) is not None


class ChatTurnMixin:
    """Brain methods that decide whether this turn can be one call with no tools."""

    _tools_until: float = 0.0  # monotonic time until which a follow-up keeps its tools

    def _chat_turn(self, user_text: str, safe_only: bool, guest: bool) -> bool:
        """Whether this turn is sent with no tool choice. Call once per turn: a turn that isn't chat keeps the
        tools for its follow-ups. Logs the outcome only, never the words."""
        if guest or safe_only or self.tool_set == ALL or self.tools is None or not len(self.tools):
            return False
        now = self.monotonic()
        last = next((m["content"] for m in reversed(self.history) if m["role"] == "assistant"), "")
        offered = isinstance(last, str) and last.rstrip().endswith("?")  # "Shall I...?": the answer may need a tool
        chat = now >= self._tools_until and not offered and is_chat(user_text)
        if not chat:
            self._tools_until = now + FOLLOW_UP_SECONDS
        log.info("Turn kind: %s", "chat, one call" if chat else "tools")
        return chat
