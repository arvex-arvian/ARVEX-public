"""The call script (#1360): "read me the call script again", and the entry the call skill will use.

The writer and its confirm loop live in `arvex/calls/script.py`. This skill holds the one current script in
memory, reads it back on request (that never changes its approval), and gives the call skill (step 2,
`arvex/skills/phone_call.py`, not built yet) `prepare_call()` to start the write and confirm loop.
"""

from __future__ import annotations

import re

from ..calls.script import SAID_FAILED, CallRequest, CallScripts, ScriptWriter
from . import Skill, SkillContext, strip_fillers

_READ = re.compile(r"(?:read (?:me |out )?|repeat |what s in |what is in |go over )(?:the |my )?call script"
                   r"(?: again)?(?: for me)?")


class CallScriptSkill(Skill):
    name = "call_script"
    order = 40  # before the web (90) and apps (100) skills

    def __init__(self) -> None:
        self.writer = ScriptWriter(client=None)  # the brain's client is set when a script is written
        self.scripts = CallScripts(self.writer)

    def match(self, text: str) -> str | None:
        return "read" if _READ.fullmatch(strip_fillers(text)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        return self.scripts.read_again()

    async def prepare_call(self, ctx: SkillContext, req: CallRequest) -> str:
        """Write, read back and confirm a script for an already parsed request. Every line is spoken on the way,
        so this returns "" (or the failure line when ARVEX isn't fully started)."""
        # TODO(step 2): arvex/skills/phone_call.py parses "call X to do Y", looks up the number and calls this.
        assistant = ctx.assistant
        brain = getattr(assistant, "brain", None)
        if assistant is None or brain is None:
            return SAID_FAILED
        self.writer.client = brain.client
        self.scripts.spend_cap = getattr(brain, "spend_cap", None)
        await self.scripts.prepare(req, assistant.confirmer, assistant.confirm_tool)
        return ""
