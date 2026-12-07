"""The last offline check result (#36): `python -m arvex.offline_check` saves it, the skill
`arvex/skills/offline_check_last.py` reads it out.

One small JSON file in ARVEX's data folder: the date, each step's PASS/FAIL/SKIP and seconds, a short spoken fix for
a failed step, and the verdict. Never what Whisper heard or the brain answered (a step's detail can hold both), and
never audio: the fix is chosen from the step's name and cause, not copied from its detail.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .config import PROJECT_ROOT

RESULT_FILE = PROJECT_ROOT / "data" / "offline-check.json"
VERSION = 1
STEPS = ("voice", "hearing", "wake word", "brain")
STATUS = {True: "PASS", False: "FAIL", None: "SKIP"}
_MISSING_WHISPER = re.compile(r"^Whisper ([\w.\-]+) isn't on this PC")
_FIXES = {"voice": "the Kokoro voice isn't ready on this PC, set it up while online",
          "hearing": "Whisper isn't ready on this PC, set it up while online",
          "wake word": "it didn't hear its wake word in the test sentence",
          "brain": "the local brain didn't answer, check it's running"}


class BadResult(ValueError):
    """The saved file is there but can't be read: broken, or written by an older or newer check."""


@dataclass(frozen=True)
class StepResult:
    name: str
    status: str  # PASS, FAIL or SKIP
    seconds: float
    fix: str = ""  # FAIL only: what to do, said as part of a sentence


@dataclass(frozen=True)
class Result:
    checked: date
    steps: tuple[StepResult, ...]
    verdict: str


def fix_for(step) -> str:
    """A short spoken fix for a failed `offline_check.Step`, without any of the words it heard or said."""
    if step.timed_out:
        return "it got stuck loading, try again once the PC is less busy"
    if step.detail.startswith("tried the internet"):
        return "it tried to use the internet"
    missing = _MISSING_WHISPER.match(step.detail)
    if step.name == "hearing" and missing:
        return f"Whisper {missing.group(1)} isn't on this PC, download it while online"
    if step.name == "hearing" and step.detail == "heard nothing":
        return "Whisper heard nothing in the test sentence"
    return _FIXES.get(step.name, "")


def from_steps(steps, verdict: str, checked: date) -> Result:
    """The result to save from `offline_check.run_checks` steps and their verdict line."""
    return Result(checked, tuple(StepResult(s.name, STATUS[s.ok], round(s.seconds, 2), fix_for(s) if s.ok is False
                                            else "") for s in steps), verdict)


def _step(data) -> StepResult:
    if not isinstance(data, dict) or data.get("name") not in STEPS or data.get("status") not in STATUS.values():
        raise BadResult(f"not a step: {data!r}")
    seconds, fix = data.get("seconds"), data.get("fix", "")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) \
            or seconds < 0:
        raise BadResult(f"not a number of seconds: {seconds!r}")
    if not isinstance(fix, str):
        raise BadResult(f"not a fix: {fix!r}")
    return StepResult(data["name"], data["status"], float(seconds), fix)


def parse(text: str) -> Result:
    """The result in `text`, or BadResult when it isn't a version-1 result."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise BadResult(f"not JSON: {exc}") from None
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise BadResult("not a version-1 offline check result")
    try:
        checked = date.fromisoformat(data["checked"])
    except (KeyError, TypeError, ValueError):
        raise BadResult("no date it was checked") from None
    steps = data.get("steps")
    if not isinstance(steps, list) or [s.get("name") if isinstance(s, dict) else s for s in steps] != list(STEPS):
        raise BadResult("not the four steps")
    verdict = data.get("verdict")
    if not isinstance(verdict, str):
        raise BadResult("no verdict")
    return Result(checked, tuple(_step(s) for s in steps), verdict)


def load(path: Path | None = None) -> Result | None:
    """The saved result, None when the check hasn't saved one, BadResult when it can't be read. Disk only."""
    path = path or RESULT_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise BadResult(f"can't read {path.name}: {exc}") from None
    return parse(text)


def save(result: Result, path: Path | None = None) -> None:
    """Write `result` whole: a half-written file is never left where the skill reads."""
    path = path or RESULT_FILE
    data = {"version": VERSION, "checked": result.checked.isoformat(),
            "steps": [{"name": s.name, "status": s.status, "seconds": s.seconds, "fix": s.fix} for s in result.steps],
            "verdict": result.verdict}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def record(steps, verdict: str, path: Path | None = None) -> None:
    """Save the check's result for ARVEX to read out; a save that fails is a line on stderr, never a crash."""
    try:
        save(from_steps(steps, verdict, date.today()), path)
    except Exception as exc:  # noqa: BLE001 - the check's own lines are already printed; saving is extra
        print(f"Couldn't save the result for ARVEX to read out: {exc}", file=sys.stderr)
