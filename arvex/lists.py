"""Named lists (shopping, to-do) kept in the local SQLite store. Blocking: call from a worker thread."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .store import Store

MAX_NAME_CHARS = 40
MAX_ITEM_CHARS = 120
MAX_ITEMS_PER_CALL = 20
MAX_ITEMS_PER_LIST = 200
MAX_LISTS = 20


class ListError(Exception):
    """A request ARVEX can explain out loud, such as an unknown item."""


@dataclass(frozen=True)
class Item:
    text: str
    done: bool

    def as_dict(self) -> dict:
        return {"text": self.text, "done": self.done}


def list_key(name: str) -> str:
    """"Shopping list", "my shopping" and "Shopping" share one key; "To-do" and "to do" share another."""
    name = re.sub(r"\b(my|the)\b", " ", name.lower())
    name = re.sub(r"\blist\b\s*$", "", name.strip())
    return re.sub(r"[^a-z0-9]", "", name)


def _clean(text: str, limit: int) -> str:
    return " ".join(str(text).split())[:limit]


class ListBook:
    def __init__(self, store: Store) -> None:
        self.store = store

    def _find(self, name: str | None) -> tuple[int, str]:
        """The list asked for, or the most recently used one when no name is given."""
        if name is None or not list_key(name):
            rows = self.store.execute("SELECT id, name FROM lists ORDER BY used_at DESC, id DESC LIMIT 1")
            if not rows:
                raise ListError("There are no lists yet. Which list do you mean?")
        else:
            rows = self.store.execute("SELECT id, name FROM lists WHERE key = ?", (list_key(name),))
            if not rows:
                raise ListError(f"There is no {_clean(name, MAX_NAME_CHARS)} list yet.")
        return int(rows[0]["id"]), str(rows[0]["name"])

    def _touch(self, list_id: int) -> None:
        self.store.execute("UPDATE lists SET used_at = ? WHERE id = ?", (time.time(), list_id))

    def names(self) -> list[str]:
        rows = self.store.execute("SELECT name FROM lists ORDER BY used_at DESC, id DESC")
        return [str(r["name"]) for r in rows]

    def items(self, name: str | None = None) -> tuple[str, list[Item]]:
        """Show a list (marks it as the last used). Open items come first, then done ones."""
        list_id, display = self._find(name)
        self._touch(list_id)
        return display, self._items(list_id)

    def _items(self, list_id: int) -> list[Item]:
        rows = self.store.execute(
            "SELECT text, done FROM list_items WHERE list_id = ? ORDER BY done, id", (list_id,))
        return [Item(str(r["text"]), bool(r["done"])) for r in rows]

    def add(self, name: str | None, texts: list[str]) -> tuple[str, list[Item], list[str]]:
        """Add items, creating the list if ``name`` is new. Returns the list name, its items and what was added.

        An item that is already open on the list is not added twice.
        """
        texts = [t for t in (_clean(t, MAX_ITEM_CHARS) for t in texts[:MAX_ITEMS_PER_CALL]) if t]
        if not texts:
            raise ListError("What should I add?")
        if name is not None and list_key(name):
            key = list_key(name)
            rows = self.store.execute("SELECT id, name FROM lists WHERE key = ?", (key,))
            if rows:
                list_id, display = int(rows[0]["id"]), str(rows[0]["name"])
            else:
                if self.store.execute("SELECT COUNT(*) AS n FROM lists")[0]["n"] >= MAX_LISTS:
                    raise ListError("That's too many lists already.")
                display = _clean(re.sub(r"(?i)\blist\s*$", "", name), MAX_NAME_CHARS).strip() or "List"
                self.store.execute("INSERT INTO lists (key, name, used_at) VALUES (?, ?, ?)",
                                   (key, display, time.time()))
                list_id = int(self.store.execute("SELECT id FROM lists WHERE key = ?", (key,))[0]["id"])
        else:
            list_id, display = self._find(None)
        existing = {i.text.casefold() for i in self._items(list_id) if not i.done}
        fresh: list[str] = []
        for text in texts:
            if text.casefold() not in existing:
                existing.add(text.casefold())
                fresh.append(text)
        # Only open items count toward the cap; ticked-off ones don't fill the list.
        if len(existing) > MAX_ITEMS_PER_LIST:
            raise ListError("That list is full.")
        added: list[str] = []
        for text in fresh:
            self.store.execute("INSERT INTO list_items (list_id, text, done, added_at) VALUES (?, ?, 0, ?)",
                               (list_id, text, time.time()))
            added.append(text)
        self._touch(list_id)
        return display, self._items(list_id), added

    def complete(self, name: str | None, text: str) -> tuple[str, list[Item], str]:
        """Tick off an open item: an exact match (any case), else the only open item containing the words."""
        list_id, display = self._find(name)
        wanted = _clean(text, MAX_ITEM_CHARS).casefold()
        if not wanted:
            raise ListError("Which item?")
        rows = self.store.execute("SELECT id, text FROM list_items WHERE list_id = ? AND done = 0 ORDER BY id",
                                  (list_id,))
        exact = [r for r in rows if str(r["text"]).casefold() == wanted]
        match = exact or [r for r in rows if wanted in str(r["text"]).casefold()]
        if not match:
            raise ListError(f"I can't see {_clean(text, MAX_ITEM_CHARS)} on the {display} list.")
        if len(match) > 1:
            options = ", ".join(str(r["text"]) for r in match[:4])
            raise ListError(f"Which one: {options}?")
        self.store.execute("UPDATE list_items SET done = 1 WHERE id = ?", (match[0]["id"],))
        self._touch(list_id)
        return display, self._items(list_id), str(match[0]["text"])
