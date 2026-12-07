"""The before/after table for #1962: `python -m arvex.skills.reply_speed_table [--since "2026-12-01 18:00"]`.

Reads `logs/arvex.log` and its rotated files (read only) and prints a markdown table of the spoken turns, split
into chat and tool turns: brain time (reply minus text) and voice start, median and worst, the command router's
time, Claude calls per turn and the median prompt tokens per call. Only the numbers and labels of three lines are
read: `Turn timing (from the end of your pause)`, `Claude calls this turn` and the `Claude read ... prompt N` token
line. Nothing from the transcript is in those lines, and no other line is looked at.

A turn's prompt lines are the ones logged since the turn before it; the ones after its Turn timing line (a tool turn
whose filler spoke first) join it when its `Claude calls this turn` line follows. The brain target is from the
ticket: chat turns median 1.2 s or less and worst 2.5 s or less.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import median

from ..console import log_file
from .reply_speed_log import log_files, parse_line

TARGET_MEDIAN = 1.2  # chat turns' brain time, seconds (#1962)
TARGET_WORST = 2.5
NO_TURNS = "no turns yet"

_AT = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
_TIMING = "Turn timing (from "
_VOICE = "Turn timing (from the end of your pause): "
_ROUTER = re.compile(r", router (\d+) ms")
_CALLS = re.compile(r", calls (\d+)\s*$")
_MORE = re.compile(r"Claude calls this turn: .*\bcalls (\d+)\s*$")
_PROMPT = re.compile(r"Claude read \S+ tokens from the cache, wrote \S+ to it, \S+ new, prompt (\d+)\s*$")


@dataclass
class Row:
    """One spoken turn's numbers."""

    kind: str | None
    brain: float | None
    voice: float
    router: int | None
    calls: int | None
    prompts: list[int] = field(default_factory=list)


def read_rows(path: Path, since: datetime | None = None) -> list[Row]:
    """Every spoken turn in the log at `path` (and its rotated files) at or after `since`. Blocking."""
    rows: list[Row] = []
    last: Row | None = None  # the newest turn, None after a typed one
    pending: list[int] = []  # prompt sizes not yet given to a turn
    for file in log_files(path):
        try:
            with file.open(encoding="utf-8", errors="replace") as f:
                lines = list(f)
        except FileNotFoundError:
            continue
        except OSError as exc:
            print(f"Couldn't read {file.name} ({type(exc).__name__})", file=sys.stderr)
            continue
        for line in lines:
            at = _AT.match(line)
            if at is None or (since is not None and datetime.fromisoformat(at.group(1)) < since):
                continue
            if (m := _PROMPT.search(line)) is not None:
                pending.append(int(m.group(1)))
            elif (m := _MORE.search(line)) is not None:
                if last is not None:  # the calls that came after the voice started belong to that turn
                    last.calls = int(m.group(1))
                    last.prompts += pending
                pending = []
            elif _TIMING in line:
                last = _row(line) if _VOICE in line else None  # a typed turn's prompts are dropped with it
                if last is not None:
                    last.prompts = pending
                    rows.append(last)
                pending = []
    return rows


def _row(line: str) -> Row | None:
    turn = parse_line(line)
    if turn is None:
        return None
    router, calls = _ROUTER.search(line), _CALLS.search(line)
    return Row(turn.kind, None if turn.reply is None else max(turn.reply - turn.text, 0.0), turn.voice,
               None if router is None else int(router.group(1)), None if calls is None else int(calls.group(1)))


def _secs(values: list[float], pick) -> str:
    return f"{pick(values):.1f} s" if values else "-"


def _cells(name: str, rows: list[Row]) -> str:
    brain = [r.brain for r in rows if r.brain is not None]
    voice = [r.voice for r in rows]
    router = [r.router for r in rows if r.router is not None]
    calls = [r.calls for r in rows if r.calls is not None]
    prompts = [p for r in rows for p in r.prompts]
    cells = [name, str(len(rows)), _secs(brain, median), _secs(brain, max), _secs(voice, median), _secs(voice, max),
             f"{median(router):.0f} ms" if router else "-", f"{sum(calls) / len(calls):.1f}" if calls else "-",
             f"{median(prompts):,.0f}" if prompts else "-"]
    return "| " + " | ".join(cells) + " |"


def table(rows: list[Row]) -> str:
    """The markdown table, with one line on the brain target under it; NO_TURNS when there are no turns."""
    if not rows:
        return NO_TURNS
    lines = ["| turns | count | brain median | brain worst | voice median | voice worst | router median "
             "| calls per turn | prompt tokens (median per call) |", "|" + "---|" * 9]
    for name, kind in (("chat", "chat"), ("tools", "tools")):
        lines.append(_cells(name, [r for r in rows if r.kind == kind]))
    lines.append(_cells("all", rows))
    lines += ["", _verdict([r.brain for r in rows if r.kind == "chat" and r.brain is not None])]
    return "\n".join(lines)


def _verdict(chat: list[float]) -> str:
    goal = f"Brain target for chat turns: median {TARGET_MEDIAN} s or less, worst {TARGET_WORST} s or less"
    if not chat:
        return f"{goal}: no chat turns to judge yet."
    met = median(chat) <= TARGET_MEDIAN and max(chat) <= TARGET_WORST
    return f"{goal}: {'met' if met else 'missed'} ({len(chat)} chat turns)."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m arvex.skills.reply_speed_table",
                                     description="Reply speed of spoken turns, as a markdown table (#1962).")
    parser.add_argument("--since", type=_since, default=None,
                        help='only turns at or after this time on this PC\'s clock, for example "2026-12-01 18:00"')
    parser.add_argument("--log", type=Path, default=None, help="the log file (default: logs/arvex.log)")
    args = parser.parse_args(argv)
    print(table(read_rows(args.log or log_file(), args.since)))
    return 0


def _since(text: str) -> datetime:
    """A local time like the log's own, so a time zone is refused rather than compared."""
    at = datetime.fromisoformat(text)
    if at.tzinfo is not None:
        raise ValueError("leave out the time zone")
    return at


if __name__ == "__main__":
    sys.exit(main())
