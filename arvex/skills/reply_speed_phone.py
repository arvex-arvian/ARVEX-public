""""How fast are you on the phone?" (#1970): the median and worst voice start of the last ten phone turns.

The phone page times each hands-free turn, from the end of speech to the first word played on the phone, and
`arvex/phone_events.py` writes it to logs/arvex.log as `[phone] voice latency total N ms reply N ms`. This reads
only those lines, in the log and its rotated files, and uses only `total`: no other log text is read or spoken.
Answered here with no Claude call. The plain "how fast are you" stays in `reply_speed.py` (the PC's own turns).
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from statistics import median

from ..console import log_file
from . import Skill, SkillContext, strip_fillers
from .reply_speed_log import LOG_BACKUPS
from .reply_speed_recent import _WORDS, RECENT_TURNS

log = logging.getLogger(__name__)

TARGET_SECONDS = 2.5  # the #1962 target: the voice starts within 2.5 s of the end of speech
SAID_NONE = "I haven't timed a phone turn yet. Talk to me on the phone first."

_MARK = "[phone] voice latency "
# The whole line as phone_events.line writes it, so a reason or any other text can't pass for a time.
_LINE = re.compile(r"\d{4}-\d{2}-\d{2} [\d:,.]+ INFO +arvex\.phone: \[phone\] voice latency total (\d+) ms"
                   r"(?: reply \d+ ms)? \(phone [\d.]+(?:, queued [\d.]+ s)?\)\s*")
_ASK = re.compile(r"how (?:fast|quick) are you on (?:the|my) phone|whats your phone reply time")
_EXTRA = ("can you", "could you", "will you", "would you", "tell me", "for me", "now")


def parse_total(line: str) -> float | None:
    """The seconds from the end of speech to the first word on the phone, or None for any other line."""
    if _MARK not in line:
        return None
    m = _LINE.fullmatch(line)
    return None if m is None else int(m.group(1)) / 1000


def read_totals(path: Path) -> list[float]:
    """Every phone turn time in the log at `path` and its rotated files, oldest first. Missing files are skipped."""
    totals: list[float] = []
    for file in [path.with_name(f"{path.name}.{i}") for i in range(LOG_BACKUPS, 0, -1)] + [path]:
        try:
            with file.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    total = parse_total(line)
                    if total is not None:
                        totals.append(total)
        except FileNotFoundError:
            continue
        except OSError as exc:
            log.warning("Couldn't read %s for phone reply times (%s)", file.name, type(exc).__name__)
    return totals


def phone_sentence(totals: list[float], count: int = RECENT_TURNS) -> str:
    """What ARVEX says for the newest `count` phone turns (oldest first in `totals`)."""
    last = totals[-count:]
    if not last:
        return SAID_NONE
    if len(last) == 1:
        side = "under" if last[0] < TARGET_SECONDS else "over"
        return (f"On your last phone turn I started speaking in {last[0]:.1f} seconds, "
                f"{side} the {TARGET_SECONDS} second target.")
    under = sum(1 for t in last if t < TARGET_SECONDS)
    turns = _WORDS.get(len(last), f"{len(last)} turns").replace("turns", "phone turns")
    return (f"Over your last {turns} I started speaking in a median of {median(last):.1f} seconds, worst "
            f"{max(last):.1f}. {under} of {len(last)} {'was' if under == 1 else 'were'} under "
            f"{TARGET_SECONDS} seconds.")


class ReplySpeedPhoneSkill(Skill):
    name = "reply_speed_phone"

    def __init__(self, log_path: Path | None = None) -> None:
        self._path = log_path

    def match(self, text: str) -> str | None:
        t = strip_fillers(text.replace("'", "").replace("’", ""), _EXTRA)
        return "phone" if _ASK.fullmatch(t) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        totals = await asyncio.to_thread(read_totals, self._path or log_file())
        return phone_sentence(totals)
