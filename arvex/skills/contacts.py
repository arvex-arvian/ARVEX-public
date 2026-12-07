"""Voice commands for the contacts list (#60): "who's in my contacts?" and "reload my contacts".

The numbers and addresses stay in arvex/contacts.py. This skill has no tools, so Claude never sees them.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from ..contacts import ContactBook
from . import Skill, SkillContext

MAX_NAMED = 5
_LIST = {"who's in my contacts", "who is in my contacts", "list my contacts", "show my contacts",
         "who are my contacts", "what's in my contacts", "what is in my contacts"}
_RELOAD = {"reload my contacts", "reload contacts", "refresh my contacts", "reload my contacts list"}
_FILLER = {"hey", "arvex", "please", "can", "you", "could", "will", "would"}


def _plain(text: str) -> str:
    words = "".join(c if c.isalnum() or c in "' " else " " for c in text.lower().replace("’", "'")).split()
    return " ".join(w for w in words if w not in _FILLER)


def _count(n: int) -> str:
    return f"{n} contact" + ("" if n == 1 else "s")


class ContactsSkill(Skill):
    name = "contacts"

    def __init__(self, path: Path | None = None) -> None:
        self.book = ContactBook(path)

    def setup(self, ctx: SkillContext) -> bool:
        self.book.load()
        return True

    def match(self, text: str) -> str | None:
        plain = _plain(text)
        if plain in _LIST:
            return "list"
        if plain in _RELOAD:
            return "reload"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "reload":
            count = await asyncio.to_thread(self.book.load)
            return f"Reloaded. I have {_count(count)}."
        names = self.book.names()
        if not names:
            return "Your contacts list is empty."
        said = f"You have {_count(len(names))}: " + ", ".join(names[:MAX_NAMED])
        if len(names) > MAX_NAMED:
            said += f", and {len(names) - MAX_NAMED} more"
        return said + "."
