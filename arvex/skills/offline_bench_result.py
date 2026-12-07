"""The last offline bench result (#41): `scripts/offline_bench.py` saves it here, the offline bench skill reads it.

One small JSON file in ARVEX's data folder: the date it ran, the warm medians ("Median s, models loaded") for the
voice, hearing and local brain (None when there was no local brain), the word accuracy and the table as printed.
Reading never runs the bench, loads a model or opens a connection.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from ..config import PROJECT_ROOT

RESULT_FILE = PROJECT_ROOT / "data" / "offline-bench.json"
VERSION = 1


class BadResult(ValueError):
    """The saved file is there but can't be read: broken, or written by an older or newer bench."""


@dataclass(frozen=True)
class Result:
    measured: date
    voice: float  # seconds, warm median
    hearing: float
    brain: float | None  # None: no local brain answered
    accuracy: float  # percent of words heard right
    table: str = ""


def _seconds(value, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise BadResult(f"not a number of seconds: {value!r}")
    return float(value)


def parse(text: str) -> Result:
    """The result in `text`, or BadResult when it isn't a version-1 result."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise BadResult(f"not JSON: {exc}") from None
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise BadResult("not a version-1 offline bench result")
    try:
        measured = date.fromisoformat(data["measured"])
    except (KeyError, TypeError, ValueError):
        raise BadResult("no date it was measured") from None
    accuracy = _seconds(data.get("accuracy"))
    if accuracy > 100:
        raise BadResult(f"accuracy over 100: {accuracy}")
    table = data.get("table", "")
    return Result(measured=measured, voice=_seconds(data.get("voice")), hearing=_seconds(data.get("hearing")),
                  brain=_seconds(data.get("brain"), optional=True), accuracy=accuracy,
                  table=table if isinstance(table, str) else "")


def load(path: Path = RESULT_FILE) -> Result | None:
    """The saved result, None when the bench hasn't saved one, BadResult when it can't be read. Disk only."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise BadResult(f"can't read {path.name}: {exc}") from None
    return parse(text)


def save(result: Result, path: Path = RESULT_FILE) -> None:
    """Write `result` to `path` whole: a half-written file is never left where the skill reads."""
    data = {"version": VERSION, **asdict(result), "measured": result.measured.isoformat()}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
