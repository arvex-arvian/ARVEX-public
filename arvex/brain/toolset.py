"""The tools sent with every turn, and the rest behind one `more_tools` tool (#1962).

Claude reads every tool schema before its first word, so sending all of them made every turn slow. Only the
CORE_TOOLS go in full; every other tool is named in `more_tools`, and Claude loads the ones it needs for this turn
only. The split is the same on every turn, so the cached prompt stays the same (any change to the tools is a cache
write). `ARVEX_TOOL_SET=all` sends every tool as before.
"""

from __future__ import annotations

import os
import re

TOOL_SET_ENV = "ARVEX_TOOL_SET"
ALL = "all"
CORE = "core"
MORE_TOOLS = "more_tools"
MAX_MATCHES = 5  # tools one words entry may load; an exact name always loads

# Sent in full on every turn: the controls, memory and the everyday PC, timer and reminder tools.
CORE_TOOLS: frozenset[str] = frozenset((
    "console", "interruptions", "memory_page", "opening_music", "set_face", "set_screens", "set_voice", "sleep",
    "remember", "suggest_memory", "forget_memory", "lists",
    "get_weather", "about_arvex", "look_at_screen", "look_through_camera",
    "set_timer", "cancel_timer", "set_alarm", "timers_left",
    "add_reminder", "cancel_reminder", "list_reminders", "snooze_reminder",
    "open_app", "close_app", "open_site",
    "pc_volume", "pc_media", "pc_brightness", "pc_lock", "pc_power",
    "clipboard_read", "clipboard_write",
))
_WORD = re.compile(r"[a-z0-9]+")


def tool_set() -> str:
    """"core" (the default) or "all"; anything else counts as the default."""
    return ALL if os.environ.get(TOOL_SET_ENV, "").strip().lower() == ALL else CORE


def split_tools(schemas: list[dict]) -> tuple[list[dict], list[dict]]:
    """(core, deferred), each in the order given, so the same tools always give the same request."""
    core = [s for s in schemas if s["name"] in CORE_TOOLS]
    return core, [s for s in schemas if s["name"] not in CORE_TOOLS]


def more_tools_schema(deferred: list[dict]) -> dict:
    """The one tool that names every deferred tool. Built from the names only, so it stays short."""
    names = ", ".join(s["name"] for s in deferred)
    return {
        "name": MORE_TOOLS,
        "description": ("Load more of your tools for this turn; only some are loaded up front. Call this first "
                        f"when you need one of these, then call it: {names}."),
        "input_schema": {"type": "object", "properties": {"names": {
            "type": "array", "items": {"type": "string"},
            "description": "Tool names from the list, or a few words of what you need (for example 'upload video')"}},
            "required": ["names"]},
    }


def pick(deferred: list[dict], entries: object) -> list[dict]:
    """The deferred tools `entries` asks for: an exact name, or every tool whose name and description hold all
    the words of an entry (up to MAX_MATCHES each). Bad input picks nothing."""
    if not isinstance(entries, list):
        return []
    chosen: dict[str, dict] = {}
    for entry in entries:
        if not isinstance(entry, str):
            continue
        exact = [s for s in deferred if s["name"] == entry.strip()]
        words = _WORD.findall(entry.lower())
        found = exact or [s for s in deferred if words and all(
            w in f"{s['name']} {s.get('description', '')}".lower() for w in words)][:MAX_MATCHES]
        for s in found:
            chosen.setdefault(s["name"], s)
    return [s for s in deferred if s["name"] in chosen]  # the registry's order, so the request is stable


def _calls(messages: list[dict]) -> list:
    """This turn's tool_use blocks. Only this turn's messages hold tool calls; the stored history is text."""
    return [block for m in messages if m.get("role") == "assistant" and isinstance(m.get("content"), list)
            for block in m["content"] if getattr(block, "type", "") == "tool_use"]


def loaded(deferred: list[dict], messages: list[dict]) -> list[dict]:
    """The deferred tools to send with this request: what this turn's `more_tools` calls asked for, and any deferred
    tool already called this turn by its exact name (the system prompt names a few, so Claude may call one without a
    lookup, and a call in the messages needs its tool in the request)."""
    entries: list = []
    called: set[str] = set()
    for block in _calls(messages):
        args = getattr(block, "input", None)
        if getattr(block, "name", "") != MORE_TOOLS:
            called.add(getattr(block, "name", ""))
        elif isinstance(args, dict) and isinstance(args.get("names"), list):
            entries.extend(args["names"])
    chosen = {s["name"] for s in pick(deferred, entries)} | called
    return [s for s in deferred if s["name"] in chosen]


def more_tools_result(block, deferred: list[dict]) -> dict:
    """The tool_result for one `more_tools` call: what was loaded, in a line each, or why nothing was."""
    args = getattr(block, "input", None)
    found = pick(deferred, args.get("names") if isinstance(args, dict) else None)
    if not found:
        text = "No tool matched. Use a name from the list in the more_tools description."
        return {"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": True}
    lines = "; ".join(f"{s['name']}: {s.get('description', '')[:160]}" for s in found)
    return {"type": "tool_result", "tool_use_id": block.id, "content": f"Loaded for this turn: {lines}",
            "is_error": False}
