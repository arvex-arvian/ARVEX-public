"""The call script writer and its confirm loop (#1360, step 3 of docs/design/phone-calls.md).

Before any call ARVEX writes a short brief with Claude Sonnet: who it speaks for, the goal, Dilshan's limits,
what it must not agree to, and an opening line that starts with the fixed AI disclosure. It reads the number
(digit by digit), the goal and the limits back through the usual `SpokenConfirmer`, and the script is approved
only by a fresh yes to that exact version. "No, change it to ..." rewrites it and asks again, at most 3 times.

Phase 1 places no call: after a yes Dilshan dials from his own phone.

Number safety: the number is checked before Claude is called, never sent to Claude, and copied into the script by
code. A reply holding a run of 6 or more digits is rejected, and an edit naming a new number is refused.

This module keeps the confirm loop (`CallScripts`) and re-exports what moved (#1737): the prompt, limits and
spoken lines live in `script_text`, the parts and parsing in `script_parts`, and Claude's writer in
`script_writer`, so `from arvex.calls.script import X` keeps working.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from ..confirm import BUSY
from ..tools.base import Tier, Tool
from ..usage import ledger as usage_ledger  # noqa: F401  (tests patch attributes on this object)
from .script_parts import (  # noqa: F401
    CallRequest,
    CallScript,
    ScriptError,
    check_number,
    has_digit_run,
    parse_reply,
    read_back,
    spoken_digits,
    user_message,
)
from .script_text import (  # noqa: F401
    CALL_SCRIPT_MODEL,
    CALL_SCRIPT_SYSTEM,
    DISCLOSURE,
    MAX_DESCRIBE_WORDS,
    MAX_DIGITS,
    MAX_GOAL_WORDS,
    MAX_ITEMS,
    MAX_TOKENS,
    MAX_VERSIONS,
    MAX_WORDS,
    MIN_DIGITS,
    MODEL_ENV,
    PAY_ANYTHING,
    READ_APPROVED,
    READ_NOT_APPROVED,
    READ_SCRIPT,
    SAID_BAD_NUMBER,
    SAID_CAP,
    SAID_CHANGING,
    SAID_FAILED,
    SAID_NEW_NUMBER,
    SAID_NO_NAME,
    SAID_NO_NUMBER,
    SAID_NO_SCRIPT,
    SAID_READY,
    SAID_WONT_PAY,
    SAID_WRITING,
    SAVE_TIMEOUT,
    WRITE_TIMEOUT,
)
from .script_writer import CallScriptReadBack, ScriptWriter

log = logging.getLogger(__name__)

Ask = Callable[[Tool, dict, Tier], Awaitable[bool]]
OnApproved = Callable[[CallScript], Awaitable[None]]


class CallScripts:
    """The current call script, one at a time, in memory. Only a yes to a version's own id approves it."""

    def __init__(self, writer: ScriptWriter, *, spend_cap: Any = None, on_approved: OnApproved | None = None) -> None:
        self._writer = writer
        self.spend_cap = spend_cap  # arvex.spendcap.SpendCap, or None
        self._on_approved = on_approved  # the call log (step 1) once it exists; until then memory only
        self._current: CallScript | None = None
        self._approved_id: str | None = None
        self._busy = False
        self.tool = CallScriptReadBack(self._lookup)

    def _lookup(self, script_id: str) -> CallScript | None:
        current = self._current
        return current if current is not None and current.id == script_id else None

    def current(self) -> CallScript | None:
        return self._current

    def approved(self) -> CallScript | None:
        current = self._current
        return current if current is not None and current.id == self._approved_id else None

    async def prepare(self, req: CallRequest, confirm: Any, ask: Ask | None = None) -> CallScript | None:
        """Write, read back and confirm a script for `req`. The approved script, or None after saying why.

        `confirm` is the `SpokenConfirmer` (its voice, `edit` and `last_result` are used); `ask` is how to put
        the question, `confirm` itself by default (the assistant passes its `confirm_tool`)."""
        say = confirm.io.say
        if self._busy:
            await say(BUSY)
            return None
        self._busy = True
        try:
            return await self._prepare(req, confirm, ask or confirm, say)
        finally:
            self._busy = False

    async def _prepare(self, req: CallRequest, confirm: Any, ask: Ask,
                       say: Callable[[str], Awaitable[None]]) -> CallScript | None:
        self._approved_id = None  # a new request never reuses an old yes, even for the same goal
        problem = check_number(req)
        if problem:
            await say(problem)
            return None
        if not await self._may_call(say):
            return None
        await say(SAID_WRITING)
        script: CallScript | None = None
        edit: str | None = None
        while True:
            try:
                script = await self._writer.write(req, edit, script)
            except ScriptError as exc:
                await say(exc.line)
                return None
            self._current, self._approved_id = script, None
            if await ask(self.tool, {"script_id": script.id}, Tier.CONFIRM):
                self._approved_id = script.id
                await self._save(script)
                await say(SAID_READY.format(name=script.name, digits=spoken_digits(script.number)))
                return script
            # A busy confirmer keeps an old edit, so only a cancel of this very question counts.
            edit = confirm.edit if confirm.last_result == "cancelled" else None
            if not edit:
                return None  # no, silence, unclear or Escape: the confirmer has said its line (Escape says none)
            if has_digit_run(edit):
                await say(SAID_NEW_NUMBER)
                return None
            if script.version >= MAX_VERSIONS:
                await say(SAID_CAP)
                return None
            if not await self._may_call(say):
                return None
            await say(SAID_CHANGING)

    async def _may_call(self, say: Callable[[str], Awaitable[None]]) -> bool:
        if self.spend_cap is None:
            return True
        allowed, line = await self.spend_cap.before_turn()
        if line:
            await say(line)
        return allowed

    async def _save(self, script: CallScript) -> None:
        if self._on_approved is None:
            return
        try:
            await asyncio.wait_for(self._on_approved(script), SAVE_TIMEOUT)
        except Exception as exc:  # the approval stands in memory either way
            log.warning("Couldn't save the approved call script (%s)", type(exc).__name__)

    def read_again(self) -> str:
        """The whole current script, spoken. Reading it never changes its approval."""
        script = self._current
        if script is None:
            return SAID_NO_SCRIPT
        limits = "".join(f", {limit}" for limit in script.limits)
        refuse = " or ".join(script.refuse) if len(script.refuse) < 3 else (
            ", ".join(script.refuse[:-1]) + " or " + script.refuse[-1])
        text = READ_SCRIPT.format(name=script.name, digits=spoken_digits(script.number), opening=script.opening,
                                  goal=script.goal, limits=limits, refuse=refuse)
        return f"{text} {READ_APPROVED if self.approved() is not None else READ_NOT_APPROVED}"
