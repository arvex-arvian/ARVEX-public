"""The lists tool: add to, read and tick off named lists (shopping, to-do) kept in SQLite."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor

from ..lists import Item, ListBook, ListError
from .base import Tier, Tool, ToolContext, ToolResult

ShowList = Callable[[str, list[dict], str | None], Awaitable[None]]
MAX_READ_ALOUD = 4


def _summary(name: str, items: list[Item]) -> str:
    open_items = [i.text for i in items if not i.done]
    if not open_items:
        return f"The {name} list is empty."
    shown = open_items[:MAX_READ_ALOUD]
    more = "" if len(open_items) <= MAX_READ_ALOUD else " The rest are on screen."
    return f"{len(open_items)} open on the {name} list. First {len(shown)}: {', '.join(shown)}.{more}"


class ListsTool(Tool):
    name = "lists"
    description = (
        "Shopping, to-do and other named lists. Actions: add (one or more items), show (read a list aloud and show "
        "it on screen), complete (tick off one item). Leave `list` out for the most recently used list. Say the "
        "list name only when the user did. Add and tick off never need asking first."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "show", "complete"]},
            "list": {"type": "string", "description": "List name, e.g. shopping or to-do"},
            "items": {"type": "array", "items": {"type": "string"}, "description": "For add"},
            "item": {"type": "string", "description": "For complete: the item to tick off"},
        },
        "required": ["action"],
    }
    tier = Tier.SAFE

    def __init__(self, book: ListBook, show: ShowList | None = None) -> None:
        self.book = book
        self.show = show
        self._lock = asyncio.Lock()
        # One worker thread: the Store is for one thread at once, and a cancelled turn can't
        # leave a database call running beside the next one (calls queue instead).
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="arvex-lists")

    async def _db(self, fn: Callable, *args):
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn, *args)

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        async with self._lock:
            if ctx.cancelled.is_set():
                return ToolResult("Cancelled.", ok=False)
            try:
                return await self._run(args, ctx)
            except ListError as exc:
                return ToolResult(str(exc), ok=False)

    async def _run(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = args.get("action")
        name = args.get("list") if isinstance(args.get("list"), str) else None
        if action == "add":
            raw = args.get("items")
            texts = [t for t in raw if isinstance(t, str)] if isinstance(raw, list) else []
            display, items, added = await self._db(self.book.add, name, texts)
            changed = added[-1] if added else None
            skipped = "" if added else " Already on the list."
            text = f"Added {', '.join(added) or 'nothing'} to the {display} list.{skipped} {_summary(display, items)}"
        elif action == "show":
            display, items = await self._db(self.book.items, name)
            changed = None
            text = _summary(display, items)
        elif action == "complete":
            item = args.get("item")
            display, items, ticked = await self._db(
                self.book.complete, name, item if isinstance(item, str) else "")
            changed = ticked
            left = sum(1 for i in items if not i.done)
            text = f"Ticked off {ticked}. {left} left on the {display} list."
        else:
            return ToolResult("Unknown action. Use add, show or complete.", ok=False)
        if self.show is not None:
            try:
                await self.show(display, [i.as_dict() for i in items], changed)
            except Exception:
                ctx.log.warning("Could not show the list on the face", exc_info=True)
        return ToolResult(text)
