"""Quick actions from the paired phone (#115): open an app, run an allow-listed command, ask for a Claude Code
job, take a screenshot, lock the PC.

The phone asks and the PC decides. A request is one of five kinds with plain, length-capped fields, and every
value must exactly match a name the PC itself offered (`QuickOptions`), so the phone never sends a path, a
shell string or a tool name. The tool call it maps to runs through `Brain.run_tool(..., source="phone")`: the
pause check, the tier gate, the confirmer at the PC (the phone can never approve), the timeout and the action
log. Claude never sees these requests.

A screenshot for the phone lives only in memory (`ShotStore`): one per token, three in all, gone after 60 s.
No aiohttp here, so all of it is easy to test.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable
from dataclasses import dataclass, field
from typing import Protocol

from .phone_shots import SHOT_SECONDS, SHOTS_TOTAL, ShotStore  # noqa: F401

FROM_PHONE = "From your phone: "  # spoken before the action in a question at the PC; never from the request

# kind -> {field: max length}. Every field is required and nothing else is accepted.
QUICK_FIELDS: dict[str, dict[str, int]] = {
    "open_app": {"app": 60},
    "run_command": {"command": 40},
    "claude_job": {"project": 40, "task": 300},
    "screenshot": {},
    "lock": {},
}
MAX_OPTIONS = 200  # apps listed on the phone

MESSAGE_CHARS = 200

PAUSED = "Tools stopped. Resume at the PC."
VOICE_LOCKED = "Voice lock is on, so that one needs you at the PC."
NOT_ALLOWED = "That isn't allowed from the phone."
DECLINED = "Declined at the PC."
NO_ANSWER = "No answer at the PC, so nothing ran."
TOO_SLOW = "That took too long, so I stopped it."
DIDNT_WORK = "That didn't work."
SHOT_READY = "Here's your screen."
LOCKED = "Locking the PC."
BUSY = "ARVEX is busy. Try again in a moment."

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def plain(value: object, limit: int) -> str | None:
    """A plain string: no control characters, whitespace squeezed, at most `limit` characters. None otherwise."""
    if not isinstance(value, str):
        return None
    text = " ".join(_CONTROL.sub(" ", value).split())
    if not text or len(text) > limit:
        return None
    return text


@dataclass
class QuickOptions:
    """What the phone may pick from, taken only from the PC's own allow-lists."""

    apps: list[str] = field(default_factory=list)
    commands: list[dict] = field(default_factory=list)  # {"id": the allow-list key, "label": what it's called}
    projects: list[str] = field(default_factory=list)
    paused: bool = False

    def to_json(self) -> dict:
        return {"paused": self.paused, "apps": self.apps[:MAX_OPTIONS], "commands": self.commands,
                "projects": self.projects}


@dataclass(frozen=True)
class QuickRequest:
    kind: str
    fields: dict


def clean_quick(raw: object, options: QuickOptions) -> QuickRequest | None:
    """The request, or None for anything else: an unknown kind, a missing or extra field, a value that is too
    long or not one of the options."""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in QUICK_FIELDS:
        return None
    wanted = QUICK_FIELDS[kind]
    if set(raw) != {"kind", *wanted}:
        return None
    fields: dict[str, str] = {}
    for name, limit in wanted.items():
        value = plain(raw[name], limit)
        if value is None:
            return None
        fields[name] = value
    allowed = {
        "app": options.apps,
        "command": [c["id"] for c in options.commands],
        "project": options.projects,
    }
    for name, choices in allowed.items():
        if name in fields and fields[name] not in choices:
            return None
    return QuickRequest(kind, fields)


def to_tool_call(req: QuickRequest) -> tuple[str, dict]:
    """The existing tool and its arguments. `run_command` gets no folder, so it runs in the command home."""
    f = req.fields
    if req.kind == "open_app":
        return "open_app", {"name": f["app"]}
    if req.kind == "run_command":
        return "run_command", {"command": f["command"]}
    if req.kind == "claude_job":
        return "claude_code_task", {"project": f["project"], "task": f["task"]}
    if req.kind == "screenshot":
        return "look_at_screen", {}
    return "pc_lock", {}


@dataclass
class QuickOutcome:
    """What the PC made of one quick action. `status` is a ToolOutcome status, or "no_answer" when a question
    at the PC got silence. `trusted`: `text` is the tool's own fixed sentence."""

    status: str
    text: str = ""
    trusted: bool = False
    image: bytes | None = None  # the screenshot, for the ShotStore only


class QuickBackend(Protocol):
    """The PC side: what the phone may pick, and running one tool call as the phone. `run` returns None when
    ARVEX is busy (a turn, a question or another quick action), so the phone gets 409 at once."""

    def options(self) -> Awaitable[QuickOptions]: ...

    def run(self, tool: str, args: dict) -> Awaitable[QuickOutcome | None]: ...


def reply_for(status: str, text: str, trusted: bool, kind: str) -> tuple[str, str]:
    """(status for the phone, message) from a tool outcome. The message is a fixed line or a trusted tool's
    own sentence, never command output or other outside text."""
    if status == "paused":
        return "paused", PAUSED
    if status == "voice_locked":
        return "refused", VOICE_LOCKED
    if status == "declined":
        return "declined", DECLINED
    if status == "no_answer":
        return "timeout", NO_ANSWER
    if status == "timeout":
        return "refused", TOO_SLOW
    if status == "done":
        if kind == "screenshot":
            return "done", SHOT_READY
        if kind == "lock":
            return "done", LOCKED
        return "done", (text[:MESSAGE_CHARS] if trusted and text else "Done.")
    if status == "failed":
        return "refused", (text[:MESSAGE_CHARS] if trusted and text else DIDNT_WORK)
    # refused before it ran: a precheck's fixed sentence is the tool's own; gate refusals get one line
    if trusted and text and not text.startswith(("not allowed", "unknown tool", "bad arguments")):
        return "refused", text[:MESSAGE_CHARS]
    return "refused", NOT_ALLOWED
