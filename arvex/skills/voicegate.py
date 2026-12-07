"""Voice commands for "only listen to enrolled voices" (#253): who was ignored, and listen to anyone or only me.

"Show ignored voices" opens the voice gate panel on the face (#898), and "hide ignored voices" closes it. "Close that"
is ours only while that panel is up. The gate itself is `arvex/speakergate.py`; this skill only talks to it through
`ctx.assistant.speaker_gate`.
"""

from __future__ import annotations

import re

from ..memory import SAID_PAGE_CLOSED
from ..speakergate import ANYONE, ENROLLED, Ignored, SpeakerGate
from . import Skill, SkillContext

_WHO = re.compile(r"(?:who|which voices?) (?:did you|have you|was) (?:hear|ignore|ignored|that)")
_ANYONE = re.compile(r"(?:listen to anyone|listen to everyone|listen to anybody|listen to everybody)")
_ONLY_ME = re.compile(r"(?:only listen to me|listen to only me|listen to me only|just listen to me)")
_PANEL = r"(?:the )?(?:ignored voices|voice gate)(?: panel)?"
_SHOW = re.compile(rf"(?:show|open|display|bring up|pull up) (?:me )?{_PANEL}")
_HIDE = re.compile(rf"(?:hide|close|dismiss) {_PANEL}")
# Vague ones the memory page and Claude need too, so only while the panel is up. "The list" is the list card's.
_WHILE_SHOWN = re.compile(r"(?:close|hide|dismiss) (?:that|this|it|the (?:page|panel))")
_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now)\b")
SPOKEN = 3  # ignored voices read out
PANEL = "gate"  # the panel's name in the hub's `panel` message

CANT = "I can't do that yet. I need your voiceprint, and voice checking has to be installed."
SAID_SHOWN = "Here are the voices I ignored."
SAID_NONE = "I haven't ignored anyone lately."
SAID_GATE_OFF = "Voice checking isn't on, so I haven't ignored anyone."


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _ago(seconds: float) -> str:
    seconds = max(0, round(seconds))
    if seconds < 60:
        return "a few seconds ago" if seconds < 10 else f"{seconds} seconds ago"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    return f"{hours} hour{'s' if hours != 1 else ''} ago"


def _describe(item: Ignored, now: float) -> str:
    line = f"{_ago(now - item.at)}, score {item.score:.2f}"
    return line + (", while media was playing" if item.media else "")


class VoiceGateSkill(Skill):
    name = "voicegate"

    def __init__(self) -> None:
        self._hub = None

    def setup(self, ctx: SkillContext) -> bool:
        self._hub = ctx.hub
        return True

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _WHO.fullmatch(t):
            return "who"
        if _ANYONE.fullmatch(t):
            return ANYONE
        if _ONLY_ME.fullmatch(t):
            return ENROLLED
        if _SHOW.fullmatch(t):
            return "show"
        if _HIDE.fullmatch(t):
            return "hide"
        if _WHILE_SHOWN.fullmatch(t) and getattr(self._hub, "panel", None) == PANEL:
            return "hide"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        gate = getattr(ctx.assistant, "speaker_gate", None)
        if request in ("show", "hide"):
            return await self._panel(ctx.hub or self._hub, gate, request == "show")
        if gate is None:
            return CANT
        if request == "who":
            items = gate.ignored[:SPOKEN]
            if not items:
                return SAID_NONE
            lines = [_describe(item, gate.now()) for item in items]
            noun = "voice" if len(items) == 1 else "voices"
            return f"I ignored {len(items)} {noun} lately. " + ". ".join(lines) + "."
        if not gate.set_mode(request):
            return CANT
        if request == ANYONE:
            return "Understood. I'll listen to anyone until you say otherwise."
        return "Understood. I'll only listen to you."

    async def _panel(self, hub, gate: SpeakerGate | None, show: bool) -> str:
        """Open the panel and fill it with the list as it is now (the face drops the event while the panel is shut),
        or close it."""
        if not show:
            if hub is not None:
                await hub.set_panel(PANEL, False)
            return SAID_PAGE_CLOSED
        gate = gate or SpeakerGate()  # no gate: an empty list with no thresholds
        if hub is not None:
            await hub.set_panel(PANEL, True)
            await hub.broadcast(gate.event())
        if not gate.has_verifier:
            return SAID_GATE_OFF
        return SAID_SHOWN if gate.ignored else SAID_NONE
