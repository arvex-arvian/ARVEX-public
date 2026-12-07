"""Writes one version of a call script with Claude, and the read-back handle for the confirmer (#1360).

Moved from `script.py` (#1737).
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Callable
from typing import Any

from ..config import _env_str
from ..tools.base import Tier, Tool, ToolContext, ToolResult
from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from .script_parts import (
    CallRequest,
    CallScript,
    ScriptError,
    check_number,
    has_digit_run,
    parse_reply,
    read_back,
    user_message,
)
from .script_text import (
    CALL_SCRIPT_MODEL,
    CALL_SCRIPT_SYSTEM,
    DISCLOSURE,
    MAX_DESCRIBE_WORDS,
    MAX_TOKENS,
    MODEL_ENV,
    SAID_FAILED,
    SAID_NEW_NUMBER,
    WRITE_TIMEOUT,
)

log = logging.getLogger(__name__)


class ScriptWriter:
    """Writes one version of a call script with Claude. `client` is an AsyncAnthropic (a fake in tests)."""

    def __init__(self, client: Any, model: str | None = None, timeout: float = WRITE_TIMEOUT) -> None:
        self.client = client
        self.model = model or _env_str(MODEL_ENV, CALL_SCRIPT_MODEL)
        self.timeout = timeout

    async def write(self, req: CallRequest, edit: str | None = None,
                    previous: CallScript | None = None) -> CallScript:
        problem = check_number(req)
        if problem:
            raise ScriptError(problem)  # before Claude is ever called
        if edit is not None and (previous is None or has_digit_run(edit)):
            raise ScriptError(SAID_NEW_NUMBER if has_digit_run(edit) else SAID_FAILED)
        try:
            reply = await asyncio.wait_for(self._call(user_message(req, edit, previous)), self.timeout)
        except Exception as exc:  # a timeout, the network, the API: never the request or reply in the log
            log.warning("Writing a call script failed (%s)", type(exc).__name__)
            raise ScriptError(SAID_FAILED) from None
        try:
            goal, limits, refuse, line = parse_reply(reply)
        except ScriptError:
            log.warning("Claude's call script was unusable; nothing kept.")
            raise
        script = CallScript(id=secrets.token_hex(8), version=previous.version + 1 if edit is not None else 1,
                            name=req.name.strip(), number=req.number.strip(), goal=goal, limits=limits,
                            refuse=refuse, opening=f"{DISCLOSURE} {line}")
        if len(read_back(script).split()) > MAX_DESCRIBE_WORDS:  # a cut question would hide part of the goal
            log.warning("A call script's read-back was too long to ask; nothing kept.")
            raise ScriptError(SAID_FAILED)
        return script

    async def _call(self, message: str) -> str:
        response = await self.client.beta.messages.create(
            model=self.model, max_tokens=MAX_TOKENS, system=CALL_SCRIPT_SYSTEM,
            messages=[{"role": "user", "content": REDACTOR.scrub(message)}])
        usage_ledger.record_api_usage_soon(self.model, getattr(response, "usage", None), WORK)
        return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")


class CallScriptReadBack(Tool):
    """Only a handle for the spoken confirmer: never offered to Claude, and never run. The question is the
    read-back of the script whose id is in ``args["script_id"]``."""

    name = "call_script"
    description = "Read a call script back before Dilshan dials."
    tier = Tier.CONFIRM
    editable = True  # "no, make it four people" comes back as an edit for a new version
    max_describe_words = MAX_DESCRIBE_WORDS

    def __init__(self, lookup: Callable[[str], CallScript | None]) -> None:
        self._lookup = lookup

    def describe(self, args: dict) -> str | None:
        script = self._lookup(str(args.get("script_id") or ""))
        return read_back(script) if script is not None else None

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise RuntimeError("only used to ask")
