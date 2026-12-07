"""Tools for long-term memory. Saving needs the owner's own words; see ``arvex/memory.py``.

The consent check reads ``ctx.user_text`` (what the owner said this turn), never the model's
arguments or any tool output, so a web page or a note cannot make ARVEX remember anything.
"""

from __future__ import annotations

import logging

from ..memory import (
    SAID_ACCEPTED,
    SAID_DB_FAILED,
    SAID_FORGOT,
    SAID_NO_FACT,
    SAID_NOTHING_PENDING,
    SAID_NOTHING_TO_FORGET,
    SAID_SAVED,
    SAID_SECRET,
    MemoryRefused,
    MemoryStore,
    clean_fact,
    fact_key,
    is_forget_request,
    is_remember_request,
    is_yes,
    looks_secret,
)
from .base import Tier, Tool, ToolContext, ToolResult

log = logging.getLogger(__name__)

_FACT = {"type": "object", "properties": {"fact": {"type": "string", "description":
         "One short fact in plain words, e.g. 'His son is called Arvian.'"}}, "required": ["fact"]}


def _same(a: str, b: str) -> bool:
    return fact_key(a) == fact_key(b)


class Remember(Tool):
    name = "remember"
    description = (
        "Save one short fact about the owner for future sessions. Call it only when the owner has just "
        "asked you to remember something, or has just said yes to your suggest_memory question. "
        "Otherwise it refuses. Then say what the result says."
    )
    input_schema = _FACT
    tier = Tier.SAFE
    untrusted = False
    timeout = 5.0

    def __init__(self, memory: MemoryStore) -> None:
        self.memory = memory

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        fact = clean_fact(args["fact"])
        pending = self.memory.pending_for_answer()
        if is_remember_request(ctx.user_text):
            source, done = "asked", SAID_SAVED
        elif pending is not None and is_yes(ctx.user_text):
            if not _same(fact, pending):
                return ToolResult("Refused: that is not the fact you suggested. Use the suggested fact.", ok=False)
            source, done = "suggested", SAID_ACCEPTED
        elif is_yes(ctx.user_text):
            return ToolResult(SAID_NOTHING_PENDING, ok=False)
        else:
            return ToolResult(
                "Refused: the owner did not ask you to remember anything. If it is worth keeping, call "
                "suggest_memory and ask first.", ok=False)
        if not fact:
            return ToolResult(SAID_NO_FACT, ok=False)
        try:
            await self.memory.add(fact, source)
        except MemoryRefused as exc:
            return ToolResult(str(exc), ok=False)
        except Exception:
            log.exception("Saving a memory failed")
            return ToolResult(SAID_DB_FAILED, ok=False)
        self.memory.clear_pending()
        log.info("Saved a memory (%s)", source)
        return ToolResult(f"Saved. Say something like: {done}")


class SuggestMemory(Tool):
    name = "suggest_memory"
    description = (
        "Propose remembering a stable, useful fact about the owner (a name, preference or routine). "
        "Saves nothing. Then ask aloud 'Shall I remember that ...?' and wait for a yes. Never suggest "
        "private things merely overheard, and at most once every few turns."
    )
    input_schema = _FACT
    tier = Tier.SAFE
    untrusted = False
    timeout = 2.0

    def __init__(self, memory: MemoryStore) -> None:
        self.memory = memory

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        fact = clean_fact(args["fact"])
        if not fact:
            return ToolResult(SAID_NO_FACT, ok=False)
        if looks_secret(fact):
            return ToolResult(SAID_SECRET, ok=False)
        self.memory.suggest(fact)
        return ToolResult("Nothing is saved yet. Now ask aloud, for example: "
                          f"'Shall I remember that {fact.rstrip('.')}?' and wait for the owner's yes.")


class ForgetMemory(Tool):
    name = "forget_memory"
    description = (
        "Delete one remembered fact when the owner asks you to forget it. Pass words describing it, or "
        "'that' for the fact just saved. Then say what the result says."
    )
    input_schema = {"type": "object", "properties": {"query": {"type": "string", "description":
                    "Words describing the fact to forget, or 'that'."}}, "required": ["query"]}
    tier = Tier.SAFE
    untrusted = False
    timeout = 5.0

    def __init__(self, memory: MemoryStore) -> None:
        self.memory = memory

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if not is_forget_request(ctx.user_text):
            return ToolResult("Refused: the owner did not ask you to forget anything.", ok=False)
        try:
            gone = await self.memory.forget_matching(args["query"])
        except Exception:
            log.exception("Forgetting a memory failed")
            return ToolResult(SAID_DB_FAILED, ok=False)
        if not gone:
            return ToolResult(SAID_NOTHING_TO_FORGET, ok=False)
        log.info("Forgot a memory")
        return ToolResult(f"Deleted. Say something like: {SAID_FORGOT}")


def memory_tools(memory: MemoryStore) -> list[Tool]:
    return [Remember(memory), SuggestMemory(memory), ForgetMemory(memory)]
