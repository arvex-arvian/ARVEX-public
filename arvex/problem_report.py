""""Report a problem" (#1099 point 2): save the last 2 minutes of ARVEX's log into data/reports/<time>/.

Phone events already reach arvex.log as `arvex.phone: [phone] ...` lines (#1396), so one cut of the log has both
the phone's side and the PC's side, in time order. A report has three files:
- `arvex.log`: every log line from the window (with any traceback lines under them)
- `phone-events.txt`: only the `[phone]` lines, for a quick look
- `summary.txt`: when, how many lines, phone events, warnings and errors, and where the log starts if it is cut short

console.py rotates arvex.log at 1 MB, so when the current file starts inside the window, arvex.log.1 is read too.

Reports stay on the PC (nothing is uploaded or filed here). Only the newest KEEP reports are kept.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

WINDOW_S = 120
KEEP = 20
TAIL_BYTES = 4 * 1024 * 1024  # enough for far more than 2 minutes of a busy log
SAVED_LINE = "Saved. I'll look at it."
# console.LOG_FORMAT: "%(asctime)s %(levelname)-5s %(name)s: %(message)s", asctime like "2026-11-27 10:00:00,123"
_STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d{3} (\w+)\s+(\S+):")
_PHONE = re.compile(r"^\S+ \S+ \w+\s+arvex\.phone\w*: \[phone\]")


@dataclass(frozen=True)
class Report:
    folder: Path
    lines: int
    phone_events: int
    warnings: int
    errors: int


def _tail(path: Path, size: int = TAIL_BYTES) -> list[str]:
    if not path.is_file():
        return []
    with path.open("rb") as f:
        f.seek(0, 2)
        start = max(0, f.tell() - size)
        f.seek(start)
        data = f.read().decode("utf-8", errors="replace")
    lines = data.splitlines()
    return lines[1:] if start else lines  # the first line of a cut is likely half a line


def _first_stamp(lines: list[str]) -> datetime | None:
    for text in lines:
        if stamp := _STAMP.match(text):
            return datetime.strptime(stamp.group(1), "%Y-%m-%d %H:%M:%S")
    return None


def _read(log_path: Path, since: datetime) -> list[str]:
    """The tail of `log_path`, with the tail of the rotated `<name>.1` in front when the window began before it."""
    lines = _tail(log_path)
    first = _first_stamp(lines)
    if first is None or first > since:
        lines = _tail(log_path.with_name(log_path.name + ".1")) + lines
    return lines


def window(lines: list[str], now: datetime, seconds: int = WINDOW_S) -> list[str]:
    """The lines logged in the last `seconds` before `now`, with each entry's continuation lines kept under it."""
    since = now - timedelta(seconds=seconds)
    kept: list[str] = []
    keeping = False
    for text in lines:
        stamp = _STAMP.match(text)
        if stamp:
            when = datetime.strptime(stamp.group(1), "%Y-%m-%d %H:%M:%S")
            keeping = since <= when <= now + timedelta(seconds=1)
        if keeping:
            kept.append(text)
    return kept


def _count(lines: list[str]) -> tuple[int, int, int]:
    levels = [m.group(2) for m in map(_STAMP.match, lines) if m]
    phone = sum(1 for text in lines if _PHONE.match(text))
    return phone, levels.count("WARNING"), sum(levels.count(x) for x in ("ERROR", "CRITICAL"))


def _prune(root: Path, keep: int) -> None:
    folders = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name)
    for old in folders[:-keep] if keep > 0 else folders:
        shutil.rmtree(old, ignore_errors=True)


def save(log_path: Path, reports_root: Path, now: datetime | None = None, seconds: int = WINDOW_S,
         keep: int = KEEP) -> Report:
    """Write a report folder for the last `seconds` of `log_path` and return what went in it."""
    now = now or datetime.now()
    since = now - timedelta(seconds=seconds)
    source = _read(log_path, since)
    lines = window(source, now, seconds)
    phone, warnings, errors = _count(lines)
    reports_root.mkdir(parents=True, exist_ok=True)
    folder = reports_root / now.strftime("%Y%m%d-%H%M%S")
    n = 1
    while True:  # mkdir, not exists(): the phone and the PC can ask in the same second
        try:
            folder.mkdir()
            break
        except FileExistsError:
            n += 1
            folder = reports_root / f"{now.strftime('%Y%m%d-%H%M%S')}-{n}"
    (folder / "arvex.log").write_text("\n".join(lines) + "\n" if lines else "", encoding="utf-8")
    phone_lines = [text for text in lines if _PHONE.match(text)]
    (folder / "phone-events.txt").write_text("\n".join(phone_lines) + "\n" if phone_lines else "", encoding="utf-8")
    summary = (f"Report asked for at {now:%Y-%m-%d %H:%M:%S}\n"
               f"Window: the last {seconds} s of {log_path.name}\n"
               f"Log lines: {len(lines)}\nPhone events: {phone}\nWarnings: {warnings}\nErrors: {errors}\n")
    first = _first_stamp(source)
    if first is None:
        summary += "Cut short: no log lines were found\n"
    elif first > since:
        summary += f"Cut short: the log starts at {first:%Y-%m-%d %H:%M:%S}\n"
    (folder / "summary.txt").write_text(summary, encoding="utf-8")
    _prune(reports_root, keep)
    return Report(folder, len(lines), phone, warnings, errors)
