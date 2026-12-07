"""Ask what this PC can run (#164): "what can this PC run?", "can this PC run a local brain?".

Answered on the PC from `arvex.hardware`, with no Claude call and no network. The full report is
`python -m arvex --hardware`.
"""

from __future__ import annotations

import asyncio
import logging
import re

from ..config import PROJECT_ROOT
from ..hardware import fit, read_hardware, spoken
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAID_FAILED = "I couldn't read this PC's hardware just now."

_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|tell me)\s+)+")
_PC = r"(?:this |my |the )?(?:pc|computer|laptop)"
_ASK = re.compile(
    rf"^(?:what (?:can|could) {_PC} run"
    rf"|can {_PC} run (?:a |the )?(?:local|offline|backup) (?:brain|model|ai)"
    rf"|(?:which|what) (?:local |offline )?(?:model|brain) (?:can|could|will) {_PC} run"
    rf"|(?:do a |run a )?hardware check)$")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


class HardwareCheckSkill(Skill):
    name = "hardware_check"

    def __init__(self, read=None) -> None:
        self.read = read or (lambda: read_hardware(PROJECT_ROOT))

    def match(self, text: str) -> bool | None:
        return True if _ASK.match(_plain(text)) else None

    async def run(self, ctx: SkillContext, request: bool) -> str:
        try:
            hw = await asyncio.to_thread(self.read)
        except Exception as exc:  # psutil missing or a drive that can't be read
            log.warning("Hardware check failed (%s)", type(exc).__name__)
            return SAID_FAILED
        return spoken(fit(hw))
