"""Where ARVEX's persona training set (#37) lives on disk, and deleting it when the daily log forgets.

Kept apart from `arvex.training_set` so the daily log can import it without pulling in the brain.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

OUT_DIR = "training"
TRAIN_FILE, EVAL_FILE = "arvex-persona-train.jsonl", "arvex-persona-eval.jsonl"
DAYS_FILE = "arvex-persona-days.json"  # the log days the examples came from, so forgetting a day reaches them
TEMP_SUFFIX = ".tmp"  # ".<file>.<random>.tmp" while a write is in flight


def training_dir(db_path: Path) -> Path:
    return db_path.parent / OUT_DIR


def _read_days(out: Path) -> list | None:
    try:
        days = json.loads((out / DAYS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return days if isinstance(days, list) else None


def _clear_temps(out: Path) -> None:
    """Delete temp files a crashed write left behind: they may hold chats, so forgetting must reach them too."""
    for name in (TRAIN_FILE, EVAL_FILE, DAYS_FILE):
        for f in out.glob(f".{name}.*{TEMP_SUFFIX}"):
            f.unlink(missing_ok=True)


def _put(path: Path, text: str) -> None:
    """Write ``text`` to a temp file next to ``path``, then swap it in, so ``path`` is always whole: old or new."""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=TEMP_SUFFIX, dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write(out: Path, train: list[dict], evals: list[dict], days: Iterable[str] = ()) -> None:
    """Replace the set file by file, keeping the days list a superset of the days of every chat on disk.

    The days file goes in first as old + new days, then the chat files, then last as the new days only. A crash or
    error at any point leaves a days list that covers every chat file, so "forget a day" still reaches them.
    Raises ``OSError`` if a file can't be written."""
    out.mkdir(parents=True, exist_ok=True)
    (out / ".gitignore").write_text("*\n", encoding="utf-8")  # private chats, wherever the folder is
    _clear_temps(out)
    new_days = sorted(set(days))
    old_days = _read_days(out)
    if old_days is None:  # chats from unknown days: drop them rather than let a new days list hide them
        for name in (TRAIN_FILE, EVAL_FILE):
            (out / name).unlink(missing_ok=True)
        old_days = []
    _put(out / DAYS_FILE, json.dumps(sorted(set(new_days) | {str(d) for d in old_days})))
    for name, records in ((TRAIN_FILE, train), (EVAL_FILE, evals)):
        _put(out / name, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    _put(out / DAYS_FILE, json.dumps(new_days))


def forget(db_path: Path, day: str | None = None, before: str | None = None) -> bool:
    """Delete the training files if they hold chats from ``day``, from before ``before``, or (neither given) at all.

    The daily log calls this when it deletes a day, everything, or expired days, so forgetting reaches these copies.
    Without a readable list of days the files go anyway: they are quick to rebuild. True if anything was deleted.
    Raises ``OSError`` if a file can't be deleted, so the log never says it forgot when it didn't."""
    out = training_dir(db_path)
    if out.is_dir():
        _clear_temps(out)  # a crashed write's leftovers may hold the day being forgotten
    files = [out / TRAIN_FILE, out / EVAL_FILE, out / DAYS_FILE]
    if not any(f.exists() for f in files):
        return False
    if day is not None or before is not None:
        days = _read_days(out)
        if days is not None and not any(
                str(d) == day or (before is not None and str(d) < before) for d in days):
            return False
    for f in files:
        f.unlink(missing_ok=True)
    return True
