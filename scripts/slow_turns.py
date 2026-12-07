"""Which slow spoken turns in ARVEX's log were real, and which were timed from an old pause (#2004).

    python scripts/slow_turns.py --day 2026-11-24 --start 13:16 --end 13:24

Lists every `Turn timing (from the end of your pause)` line the bug watcher counts as slow (voice >= 8 s or
text >= 3 s): its time, slow kind, step times (speech to text, reply, voice), slowest step, Claude's time to first
token, the CPU and the step "Why slow?" named. The reply step reads `brain` when Claude answered (`kind` on the
line), `skill` when the command router ran and Claude wasn't asked, and `reply` in older lines that can't tell.
Each turn is labelled:
- **phantom**: no `Heard: speech` line since the previous `Turn timing` line, or the last one was then ignored as
  ARVEX's own voice or an unknown voice, or dropped, so the turn was timed from an earlier pause (the cause #2009
  fixed);
- **real**: fresh speech came just before it.
A filler ("um") followed by a typed question still reads as real here: nothing in the log tells them apart. For a
real Claude turn the reply step is close to the Claude times; a much longer one points to an old pause.

Times and numbers only, never words. Reads `logs/arvex.log` and its rotated files on this PC; no network, no writes.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arvex.glitches_rules import SLOW_TEXT, SLOW_VOICE  # noqa: E402
from arvex.skills.reply_speed_log import LOG_BACKUPS  # noqa: E402
from arvex.slowness import CPU_BUSY  # noqa: E402

LOG = Path(__file__).resolve().parent.parent / "logs" / "arvex.log"
SLOW_LINE_WINDOW = 1.0  # seconds: "Slow reply" is logged just before its own Turn timing line

_STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) ")
_NUM = r"(\d+(?:\.\d+)?)"
_TURN = re.compile(rf"Turn timing \(from the end of your pause\): text {_NUM} s, reply (?:{_NUM} s|-), "
                   rf"voice {_NUM} s(?:.*?, claude ([\d./-]+) s)?")
_ROUTER, _KIND = re.compile(r", router \d+ ms"), re.compile(r", kind \w+")  # assistant_parts/types.turn_note
_IGNORED = ("ignored ARVEX's own voice", "ignored an unknown voice", "Dropped a turn")  # Heard, then no turn
_WHY = (("Turning your speech", "stt"), ("The AI service took", "brain"), (" command took ", "skill"),
        ("The voice took", "voice"))
_CPU = re.compile(r"CPU was (\d+)% busy")


@dataclass(frozen=True)
class SlowTurn:
    at: datetime
    kind: str  # "voice" or "text": the bug watcher's label (voice first, as in glitches_rules)
    steps: dict[str, float]  # "stt", "brain"/"skill"/"reply" (see above), "voice"; a missing step is left out
    claude: str  # Claude's seconds to first token per call, as logged ("0.9/1.4"), or "-"
    cpu: str  # "93%" when "Why slow?" named a busy CPU; "<85%" when it didn't (or the CPU was unknown, which the
    #           log can't tell apart); "-" with no Slow reply line
    why_slow: str  # the step "Why slow?" named, or "-"
    label: str  # "real" or "phantom"

    @property
    def slowest(self) -> str:
        return max(self.steps, key=lambda k: self.steps[k])


def _stamp(line: str) -> datetime | None:
    m = _STAMP.match(line)
    return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S,%f") if m else None


def slow_turns(lines: Iterable[str]) -> Iterator[SlowTurn]:
    """The slow spoken turns in `lines` (oldest first), with their labels."""
    fresh = False  # a Heard line since the last turn that wasn't then ignored or dropped
    why: tuple[datetime, str] | None = None  # the last Slow reply line: when, and its reason
    for line in lines:
        at = _stamp(line)
        if at is None:
            continue
        if "Heard: speech " in line:
            fresh = True
        elif any(mark in line for mark in _IGNORED):
            fresh = False
        elif "Slow reply (" in line:
            why = (at, line.split("): ", 1)[-1])
        elif "Turn timing (from " in line:
            m = _TURN.search(line)
            if m is not None:
                turn = _turn(at, m, line, fresh, why)
                if turn is not None:
                    yield turn
            fresh, why = False, None


def _turn(at: datetime, m: re.Match, line: str, fresh: bool, why: tuple[datetime, str] | None) -> SlowTurn | None:
    text, reply, voice = float(m.group(1)), None if m.group(2) is None else float(m.group(2)), float(m.group(3))
    kind = "voice" if voice >= SLOW_VOICE else "text" if text >= SLOW_TEXT else None
    if kind is None:
        return None
    steps = {"stt": text}
    if reply is not None:
        answer = "brain" if _KIND.search(line) else "skill" if _ROUTER.search(line) else "reply"
        steps[answer] = round(reply - text, 1)
    steps["voice"] = round(voice - (reply if reply is not None else text), 1)
    reason = why[1] if why is not None and 0 <= (at - why[0]).total_seconds() <= SLOW_LINE_WINDOW else None
    cpu = "-" if reason is None else (f"{c.group(1)}%" if (c := _CPU.search(reason)) else f"<{CPU_BUSY:.0f}%")
    named = next((step for mark, step in _WHY if reason and mark in reason), "-")
    return SlowTurn(at, kind, steps, m.group(4) or "-", cpu, named, "real" if fresh else "phantom")


def read_lines(path: Path) -> Iterator[str]:
    """The log at `path` and its rotated files, oldest first. A missing file is skipped; others raise."""
    for file in [path.with_name(f"{path.name}.{i}") for i in range(LOG_BACKUPS, 0, -1)] + [path]:
        if file.exists():
            with file.open(encoding="utf-8", errors="replace") as f:
                yield from f


def row(t: SlowTurn) -> str:
    steps = "  ".join(f"{k} {v:.1f}" for k, v in t.steps.items())
    return (f"{t.at:%Y-%m-%d %H:%M:%S}  {t.kind:<10} {steps:<30} slowest {t.slowest:<6} claude {t.claude:<9} "
            f"cpu {t.cpu:<5} why-slow {t.why_slow:<6} {t.label}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="List slow spoken turns from ARVEX's log, phantom or real (#2004).")
    p.add_argument("--log", type=Path, default=LOG)
    p.add_argument("--day", help="YYYY-MM-DD; all days when left out")
    p.add_argument("--start", default="00:00", help="HH:MM, inclusive")
    p.add_argument("--end", default="23:59", help="HH:MM, inclusive to the end of that minute")
    args = p.parse_args(argv)
    if not any(args.log.with_name(f"{args.log.name}{s}").exists()
               for s in ["", *(f".{i}" for i in range(1, LOG_BACKUPS + 1))]):
        print(f"No log at {args.log} or its rotated files: the turns may have rotated away.", file=sys.stderr)
        return 1
    found = [t for t in slow_turns(read_lines(args.log))
             if (args.day is None or f"{t.at:%Y-%m-%d}" == args.day) and args.start <= f"{t.at:%H:%M}" <= args.end]
    for t in found:
        print(row(t))
    phantom = sum(t.label == "phantom" for t in found)
    print(f"{len(found)} slow spoken turns: {phantom} phantom, {len(found) - phantom} real.")
    if not found:
        print("None found: the log for that window may have rotated away.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
