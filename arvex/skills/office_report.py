"""Say the latest short office report (#2374): "ARVEX, office report", "read me the office report".

scripts/office-pc/daily_report.py writes its lines to daily_report_last.json on each 10am and 5pm run. This reads that
file and speaks them, without the link: no network, no Claude. No file yet: "No office report yet." A report over a
day old starts with when it was made. "How's the office?" stays with office_status.py: only "office report" asks
match here. ARVEX_OFFICE_REPORT_FILE moves the file (blank: C:\\gitea\\office-tools\\daily_report_last.json).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime
from pathlib import Path

from . import Skill, SkillContext, env_str, strip_fillers

DEFAULT_FILE = r"C:\gitea\office-tools\daily_report_last.json"
NO_REPORT = "No office report yet."
OLD = 24 * 3600
MAX_LINES = 12
MAX_CHARS = 200  # one line of the report; a longer one is not the report's
_ASK = re.compile(r"(?:(?:read|give|tell|play)(?: me)? |what(?: s|s| is) )?(?:the |our )?(?:latest |last |new )?"
                  r"office report(?: now)?")


def report_text(path: Path, now: float) -> str:
    """What ARVEX says for the saved report at `path`."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return NO_REPORT
    lines = data.get("lines") if isinstance(data, dict) else None
    at = data.get("at") if isinstance(data, dict) else None
    if not isinstance(lines, list) or not isinstance(at, (int, float)) or isinstance(at, bool):
        return NO_REPORT
    said = [line.strip() for line in lines[:MAX_LINES] if isinstance(line, str) and 0 < len(line.strip()) <= MAX_CHARS]
    if not said:
        return NO_REPORT
    text = " ".join(said)
    if now - at > OLD:
        try:
            made = datetime.fromtimestamp(at)
        except (OverflowError, OSError, ValueError):  # 1e20, -inf, or a negative time on Windows
            return NO_REPORT
        text = f"This report is from {made.day} {made:%B} at {made:%H:%M}. {text}"
    return text


class OfficeReportSkill(Skill):
    name = "office_report"

    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self.path = Path(DEFAULT_FILE)

    def setup(self, ctx: SkillContext) -> bool:
        self.path = Path(env_str("ARVEX_OFFICE_REPORT_FILE", "").strip() or DEFAULT_FILE)
        return True

    def match(self, text: str) -> str | None:
        return "report" if _ASK.fullmatch(strip_fillers(text)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        return await asyncio.to_thread(report_text, self.path, self.clock())
