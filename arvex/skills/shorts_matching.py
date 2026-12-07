"""`ShortsMatchMixin`: how the Shorts skill matches spoken requests, moved out of `shorts.py` (#1745). A plain class;
`ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import re

from ..youtube import channels, styles
from .shorts_patterns import (
    _DEFAULT_SET,
    _DIALOGUE,
    _DIALOGUE_CANCEL,
    _DIALOGUE_TAIL,
    _MAKE,
    _NOT_A_CHANNEL,
    _READ,
    _SHORTER_IT,
    _SHORTER_SCRIPT,
    _STYLE_CLEAR,
    _STYLED_TOPIC,
    _STYLES,
    _TEMPLATE_OF,
    _USE,
    _VOICE,
    _WHEN_POST,
    _WHICH_CHANNELS,
    _WRITE,
)
from .shorts_prompts import Request
from .shorts_said import DIALOGUE_ASK_FOR, MAX_TOPIC_WORDS, SHORTER_AFTER_WINDOW
from .shorts_script import _plain


class ShortsMatchMixin:
    # --- matching ---

    def _template_said(self, said: str | None) -> str | None:
        """The template id `said` names ('t3', 'tea three', 'slam word'), even an unknown 'T9'; None when it
        isn't a template at all, so "use a different style" stays ordinary chat."""
        if not said:
            return None
        found = styles.said_id(said)
        if found:
            return found
        named = styles.find(self.templates, said)
        return named.id if named else None

    def match(self, text: str) -> Request | None:
        t = _plain(text)
        if _WHICH_CHANNELS.fullmatch(t):
            return ("channels",)
        found = _WHEN_POST.fullmatch(t)
        if found:
            return self._channel_request(found.group("channel"), "slot")
        if (answer := self._dialogue_answer(t)) is not None:
            return ("pick", answer)
        found = _DIALOGUE.fullmatch(t)
        if found:
            return self._dialogue_request(found)
        found = _MAKE.fullmatch(t)
        if found:
            topic = found.group("topic")
            if not 1 <= len(topic.split()) <= MAX_TOPIC_WORDS:
                return None
            return self._channel_request(found.group("channel"), "make", topic)
        found = _WRITE.fullmatch(t)
        if found:
            topic = found.group("topic")
            styled = _STYLED_TOPIC.fullmatch(topic)
            template = self._template_said(styled and (styled.group("a") or styled.group("b") or styled.group("c")))
            if styled and template:
                topic = styled.group("topic")
            if not 1 <= len(topic.split()) <= MAX_TOPIC_WORDS:
                return None
            return ("write", topic, template) if styled and template else ("write", topic)
        found = _TEMPLATE_OF.fullmatch(t)
        if found:
            return self._channel_request(found.group("channel"), "template_of")
        found = _DEFAULT_SET.fullmatch(t)
        if found:
            template = self._template_said(found.group("which") or found.group("back"))
            word = found.group("channel") or found.group("channel2")
            return self._channel_request(word, "default", template) if template else None
        if _STYLES.fullmatch(t):
            return ("styles", "")
        if _STYLE_CLEAR.fullmatch(t):
            return ("style_clear", "")
        use = _USE.fullmatch(t)
        if use:
            if use.group("which"):
                return ("use", "")
            template = self._template_said(use.group("a") or use.group("b") or use.group("c"))
            return ("use", template) if template else None
        if _SHORTER_SCRIPT.fullmatch(t):
            return ("shorter", "")
        if _SHORTER_IT.fullmatch(t) and self._last_at and self.clock() - self._last_at <= SHORTER_AFTER_WINDOW:
            return ("shorter", "")
        if _READ.fullmatch(t):
            return ("read", "")
        if _VOICE.fullmatch(t):
            return ("voice", "")
        return None

    def _dialogue_request(self, found: re.Match[str]) -> Request | None:
        """("dialogue", channel id or "", topic): the character comes from "with Byte", "Byte versus a hacker" or
        "a Revo dialogue Short"; "" means ask. None when the topic is empty or too long."""
        tail = _DIALOGUE_TAIL.fullmatch(found.group("topic"))
        topic = tail.group("topic") if tail else ""
        if not 1 <= len(topic.split()) <= MAX_TOPIC_WORDS:
            return None
        named = (channels.find(w) for w in (tail.group("with"), found.group("cast"), found.group("who")) if w)
        channel = next((c for c in named if c is not None), None)
        return ("dialogue", channel.id if channel else "", topic)

    def _dialogue_answer(self, t: str) -> str | None:
        """'byte', 'revo', 'nova' or 'cancel' when `t` answers a pending "Byte or Revo, sir?"; else None."""
        if self._dialogue_ask is None or self.clock() - self._dialogue_ask[1] > DIALOGUE_ASK_FOR:
            return None
        if t in _DIALOGUE_CANCEL:
            return "cancel"
        word = t.removeprefix("the ")
        word = {"owl": "byte", "mechanic": "revo"}.get(word, word)
        channel = channels.find(word) if " " not in word else None
        return channel.id if channel else None

    @staticmethod
    def _channel_request(word: str, kind: str, *rest: str) -> Request | None:
        """(kind, channel id, *rest) for a channel name, ("unknown",) for any other name, None for a word that
        isn't a name at all ("youtube", "it"), so those requests go elsewhere."""
        channel = channels.find(word)
        if channel is not None:
            return (kind, channel.id, *rest)
        return None if word in _NOT_A_CHANNEL else ("unknown",)
