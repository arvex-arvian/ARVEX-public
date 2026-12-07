""""What's using your ports?" (#1097): who holds the face, phone and starter ports, answered locally with no Claude
call. Read-only: it names the programs and never stops one. Only names are spoken, never a command line.
"""

from __future__ import annotations

import asyncio
import re

from .. import ports
from ..phone import DEFAULT_PHONE_PORT
from ..starter_procs import DEFAULT_FACE_PORT, DEFAULT_STARTER_PORT  # not ..starter: no aiohttp app or .env
from . import Skill, SkillContext, env_int, strip_fillers

# strip_fillers turns "what's" into "what s" and drops ARVEX's name, so "ARVEX's ports" is "s ports".
_ASK = re.compile(r"(?:(?:what|who)(?: s| is)?|whats|which programs? (?:are|is)) (?:using|on|holding) "
                  r"(?:your|the|s) ports|(?:check|show me|show) (?:your|the) ports|are your ports (?:free|ok|okay)")
_EXTRA = ("can you", "could you", "right now", "now")
_ROLES = {"face": "Face", "phone": "Phone", "starter": "Starter"}


def holder_words(h: ports.Holder | None) -> str:
    """One port's holder in a few spoken words: never its command line."""
    if h is None:
        return "free"
    if h.kind == ports.SELF:
        return "me"
    if h.kind == ports.STARTER:
        return "the starter"
    if h.kind == ports.ARVEX:
        return f"another ARVEX, process {h.pid}"
    return f"another program, {h.name}" if h.name else f"another program, process {h.pid}"


def report_line(report: list[tuple[str, int, ports.Holder | None]]) -> str:
    return " ".join(f"{_ROLES.get(role, role.title())} port {port}: {holder_words(h)}." for role, port, h in report)


class PortCheckSkill(Skill):
    name = "port_check"

    def match(self, text: str) -> str | None:
        return "ports" if _ASK.fullmatch(strip_fillers(text, _EXTRA)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        wanted = {"face": getattr(ctx.settings, "port", None) or DEFAULT_FACE_PORT,
                  "phone": env_int("ARVEX_PHONE_PORT", DEFAULT_PHONE_PORT),
                  "starter": env_int("ARVEX_STARTER_PORT", DEFAULT_STARTER_PORT)}
        return report_line(await asyncio.to_thread(ports.port_report, wanted))
