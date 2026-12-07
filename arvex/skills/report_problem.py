""""ARVEX, report a problem" (#1099 point 2): save the last 2 minutes of phone events and the PC log for a look later.

The report goes to data/reports/<time>/ on the PC (arvex/problem_report.py). Nothing is uploaded and no ticket is
filed. "Report a bug" stays with developer mode, which files a ticket.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from pathlib import Path

from .. import problem_report
from ..config import PROJECT_ROOT
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

_EXTRA = ("can you", "could you", "will you", "would you", "for me", "now", "just", "quickly")
_ASK = re.compile(r"(?:report|save|log) (?:a|an|the|this|that) (?:problem|issue|glitch)"
                  r"|something (?:went|is|s) wrong(?: (?:save|report) it)?"
                  r"|(?:save|report) (?:a )?problem report")


def _log_path() -> Path:
    from ..console import log_file  # lazy: console pulls in the logging setup
    return log_file()


class ReportProblemSkill(Skill):
    name = "report_problem"
    guest_ok = False  # the report holds the PC log, so only Dilshan's voice asks for one

    def __init__(self, log_path: Callable[[], Path] | None = None, reports_root: Path | None = None,
                 save: Callable[..., problem_report.Report] | None = None) -> None:
        self.log_path = log_path or _log_path
        self.reports_root = reports_root or PROJECT_ROOT / "data" / "reports"
        self.save = save or problem_report.save

    def match(self, text: str) -> str | None:
        return "report" if _ASK.fullmatch(strip_fillers(text, _EXTRA)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        try:
            report = await asyncio.to_thread(self.save, self.log_path(), self.reports_root)
        except Exception as exc:  # a full disk or a locked file must still get a spoken answer
            log.warning("Problem report not saved (%s)", type(exc).__name__)
            return "I couldn't save the report."
        log.info("Problem report saved: %s (%d lines, %d phone events)", report.folder.name, report.lines,
                 report.phone_events)
        return problem_report.SAVED_LINE
