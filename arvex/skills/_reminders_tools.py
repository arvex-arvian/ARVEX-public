"""Reminders (#90): the tools Claude calls to add, list, cancel and snooze reminders (split out in #1746)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from ..tools import Tier, Tool, ToolContext, ToolResult
from ._reminders_base import DEFAULT_SNOOZE, REPEATS, SAID_BAD_TIME, ReminderError

if TYPE_CHECKING:
    from .reminders import ReminderSkill

# ---------------------------------------------------------------- tools


def _parse_due(raw: object) -> datetime:
    """A local ISO time, or an aware one converted to local. ReminderError when it isn't one."""
    if not isinstance(raw, str) or not raw.strip():
        raise ReminderError(SAID_BAD_TIME)
    value = raw.strip()
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ReminderError(SAID_BAD_TIME) from None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


def _item_id(args: dict) -> int | None:
    value = args.get("id")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class _ReminderTool(Tool):
    tier = Tier.SAFE  # only touches ARVEX's own database
    untrusted = False  # the results are our own sentences and the owner's own words
    timeout = 15.0

    def __init__(self, skill: ReminderSkill) -> None:
        self.skill = skill


class AddReminderTool(_ReminderTool):
    name = "add_reminder"
    description = (
        "Set a reminder that survives a restart. Use it only for 'remind me to...', 'remind me about... at/in/on...' "
        "or 'set a reminder'. due_at is the LOCAL time as ISO 8601 without any offset, e.g. 2026-10-27T10:00:00, "
        "worked out from the date and time you were given. If the owner gave no day or time, ask first; never guess. "
        "A bare hour with no a.m. or p.m. means the next one ahead. Say the tool's sentence as it is."
    )
    input_schema = {"type": "object", "properties": {
        "text": {"type": "string", "description": "What to say, short, in the owner's words turned toward them "
                 "('call your mum'), without 'remind me to'."},
        "due_at": {"type": "string", "description": "Local ISO time with no offset: 2026-10-27T10:00:00"},
        "repeat": {"type": "string", "enum": list(REPEATS), "description": "none (default), daily, weekly "
                   "(same weekday as due_at) or weekdays (Monday to Friday)."}},
        "required": ["text", "due_at"]}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Not set.", ok=False)
        repeat = args.get("repeat") or "none"
        text = args.get("text")
        said, ok = await self.skill.add(text if isinstance(text, str) else "", args.get("due_at"), repeat)
        return ToolResult(said, ok=ok)


class ListRemindersTool(_ReminderTool):
    name = "list_reminders"
    description = (
        "List the owner's pending reminders, soonest first, each with its id. Give the soonest three as 'text, when', "
        "then say how many more. Never read ids aloud."
    )
    input_schema = {"type": "object", "properties": {}}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult(await self.skill.list_text())


class CancelReminderTool(_ReminderTool):
    name = "cancel_reminder"
    description = (
        "Cancel a pending reminder. Take the id from list_reminders, and ask which one when two match. "
        "Say the tool's sentence as it is."
    )
    input_schema = {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Not cancelled.", ok=False)
        said, ok = await self.skill.cancel(_item_id(args))
        return ToolResult(said, ok=ok)


class SnoozeReminderTool(_ReminderTool):
    name = "snooze_reminder"
    description = (
        "Remind the owner about a reminder again later. Take the id from list_reminders, and ask which one when two "
        "match. Without an id it snoozes the reminder just delivered. minutes defaults to 10. "
        "Say the tool's sentence as it is."
    )
    input_schema = {"type": "object", "properties": {
        "minutes": {"type": "integer", "description": "How long to snooze, default 10."},
        "id": {"type": "integer"}}}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Not snoozed.", ok=False)
        minutes = args.get("minutes")
        minutes = minutes if isinstance(minutes, int) and not isinstance(minutes, bool) else DEFAULT_SNOOZE
        said, ok = await self.skill.snooze(minutes, _item_id(args))
        return ToolResult(said, ok=ok)
