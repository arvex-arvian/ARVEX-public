""""Who's enrolled?", "make amma family", "make amma a guest", "forget thambi's voice" (#254).

The owner's commands for family voices, answered by ARVEX itself with no call to Claude. A family member or guest
never reaches a skill (their turns take the guest path), and changing a level or removing a voice is Confirm tier,
so the voice lock wants the owner's own voice for it. Levels are explained in arvex/voiceroles.py.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..tools import Tier
from ..voiceid import VoiceIdError, delete_voice
from ..voiceroles import FAMILY, GUEST, OWNER_NAME, people, set_role
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

_NAME = r"([a-z][a-z0-9_-]{0,31})"
_LIST = re.compile(r"whos enrolled|who is enrolled|whose voices do you know|who can you recognise"
                   r"|who can you recognize|list (?:the )?enrolled voices")
_FAMILY = re.compile(rf"make {_NAME} (?:a )?family(?: member)?")
_GUEST = re.compile(rf"make {_NAME} (?:a )?guest")
_REMOVE = re.compile(rf"(?:forget|remove|delete) {_NAME}s voice(?:print)?")
_SAID = {FAMILY: "family", GUEST: "a guest"}


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", "").replace("’", ""), ("can you", "could you", "will you", "would you"))


class FamilySkill(Skill):
    name = "family"

    def match(self, text: str) -> str | tuple[str, str] | None:
        t = _plain(text)
        if _LIST.fullmatch(t):
            return "list"
        for kind, pattern in (("family", _FAMILY), ("guest", _GUEST), ("remove", _REMOVE)):
            if m := pattern.fullmatch(t):
                return (kind, m.group(1))
        return None

    def tier_for(self, request: object) -> Tier:
        # Giving someone a level or removing a voice is the owner's call, so it needs his voice.
        return Tier.SAFE if request == "list" else Tier.CONFIRM

    async def run(self, ctx: SkillContext, request: str | tuple[str, str]) -> str:
        voice_dir = getattr(ctx.settings, "voice_dir", None)
        if voice_dir is None:
            return "I can't find the saved voices."
        voice_dir = Path(voice_dir)
        if request == "list":
            return await asyncio.to_thread(list_line, voice_dir)
        kind, name = request
        if name == OWNER_NAME:
            return "That's you. You always have every permission."
        if kind == "remove":
            try:
                gone = await asyncio.to_thread(delete_voice, voice_dir, name)
            except VoiceIdError:
                return "That isn't a name I know."
            return f"I've forgotten {name.title()}'s voice." if gone else f"I don't know {name.title()}'s voice."
        role = FAMILY if kind == "family" else GUEST
        try:
            await asyncio.to_thread(set_role, voice_dir, name, role)
        except ValueError:
            return f"I don't know {name.title()}'s voice yet. Enrol it first."
        except OSError as exc:
            log.warning("Couldn't save a voice level (%s)", type(exc).__name__)
            return "I couldn't save that."
        return f"Done. {name.title()} is {_SAID[role]} now."


def list_line(voice_dir: Path) -> str:
    """"I know three voices: Dilshan, the owner; Amma, family; Thambi, a guest." """
    found = people(voice_dir)
    if not found:
        return "I don't know anyone's voice yet."
    words = {"owner": "the owner", FAMILY: "family", GUEST: "a guest"}
    parts = [f"{name.title()}, {words[role]}" for name, role in found.items()]
    count = {1: "one voice", 2: "two voices", 3: "three voices"}.get(len(parts), f"{len(parts)} voices")
    return f"I know {count}: " + "; ".join(parts) + "."
