""""ARVEX, check the phone starter" (#1968): is the starter that lets the phone open ARVEX running, and on the code
that is on disk? Answered locally in one sentence, with no Claude call and no HTTP call (the starter's API needs a
phone's token). Read-only: it looks at the starter's port, data/starter.json (written by the starter when it starts
listening) and HEAD in .git. Only a program's name is spoken, never its command line.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from .. import ports
from ..codeversion import disk_version
from ..config import PROJECT_ROOT
from ..starter_procs import DEFAULT_STARTER_PORT  # not ..starter: no aiohttp app or .env
from . import Skill, SkillContext, env_int, strip_fillers

RECORD_FILE = PROJECT_ROOT / "data" / "starter.json"  # the same file as arvex/starter_serve.py writes

_ASK = re.compile(r"(?:check|test) (?:on )?(?:the |your |my )?(?:phone )?starter"
                  r"|is (?:the |your |my )?(?:phone )?starter (?:up to date|running|up|working|ok|okay|current)"
                  r"|is (?:the |your |my )?(?:phone )?starter on (?:the )?(?:latest|new|newest|current) "
                  r"(?:code|version)")
_EXTRA = ("can you", "could you", "for me", "right now", "now", "still")

UP_TO_DATE = "The phone starter is running and up to date."
OLD_CODE = "The phone starter is running old code; it will restart within a minute."
TOO_OLD = "The phone starter is running, but it's too old to report its version; restart it with " \
          "scripts\\install-starter.bat."
UNKNOWN = "The phone starter is running, but I can't tell which version it has."
NOT_RUNNING = "The phone starter isn't running; run scripts\\install-starter.bat on the PC."


def _record(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def starter_line(held: ports.Holder | None, record: dict, on_disk: str | None) -> str:
    """The one-sentence answer, from the port's holder, the starter's record and the version on disk."""
    if held is None:
        return NOT_RUNNING
    if held.kind != ports.STARTER:
        return f"Something else holds the starter's port, {held.label}."
    if record.get("pid") != held.pid:  # a starter from before #1968 writes no record, or left an old one
        return TOO_OLD
    version = record.get("version")
    if not isinstance(version, str) or on_disk is None:
        return UNKNOWN
    return UP_TO_DATE if version == on_disk else OLD_CODE


def check(port: int, record_file: Path | None = None, root: Path | None = None) -> str:
    """Blocking (it lists the PC's ports and reads two small files): call it from a thread."""
    return starter_line(ports.holder(port), _record(record_file or RECORD_FILE), disk_version(root or PROJECT_ROOT))


class StarterCheckSkill(Skill):
    name = "starter_check"

    def match(self, text: str) -> str | None:
        return "starter" if _ASK.fullmatch(strip_fillers(text, _EXTRA)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        return await asyncio.to_thread(check, env_int("ARVEX_STARTER_PORT", DEFAULT_STARTER_PORT))
