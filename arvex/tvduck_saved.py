"""What the TV duck saves to put back after a crash (#85), split out of `arvex/tvduck.py` (#1731).

Only app names and numbers are saved: no audio, no text, no titles. `TvDuck` reads and writes the file through
`SavedDuck`; `from arvex.tvduck import X` keeps working for every name here.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("arvex.tvduck")  # the same logger name as before the split


@dataclass(frozen=True)
class _Ducked:
    key: str  # "chrome.exe:1234"; after a restart only the app name before the colon still means anything
    level: float  # what it was before
    muted: bool
    set: float  # what ARVEX turned it down to

    @property
    def app(self) -> str:
        return self.key.rsplit(":", 1)[0]


def _app(key: str) -> str:
    return key.rsplit(":", 1)[0]


class SavedDuck:
    """The saved file's reading and writing, for `TvDuck` (which sets every attribute below)."""

    saved_path: Path | None
    on: bool
    _ducked: list[_Ducked]
    _left: list[_Ducked]
    _file_lock: threading.Lock

    def _read(self) -> dict:
        if self.saved_path is None or not self.saved_path.is_file():
            return {}
        try:
            data = json.loads(self.saved_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("The saved sound setting in %s can't be read; ignoring it.", self.saved_path.name)
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self) -> None:
        if self.saved_path is None:
            return
        with self._file_lock:
            self._write()

    def _write(self) -> None:
        restore = [{"app": e.key, "level": e.level, "muted": e.muted, "set": e.set} for e in self._ducked + self._left]
        tmp = self.saved_path.with_name(self.saved_path.name + ".tmp")
        try:
            self.saved_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"on": self.on, "restore": restore}), encoding="utf-8")
            os.replace(tmp, self.saved_path)
        except OSError as exc:
            log.warning("Couldn't save the sound setting (%s); it lasts until ARVEX restarts.", exc)


def _entries(raw: object) -> list[_Ducked]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("app"), str):
            continue
        level, was_set, muted = item.get("level"), item.get("set"), item.get("muted", False)
        if (isinstance(level, (int, float)) and isinstance(was_set, (int, float)) and isinstance(muted, bool)
                and not isinstance(level, bool) and not isinstance(was_set, bool)):
            out.append(_Ducked(item["app"], min(1.0, max(0.0, float(level))), muted, float(was_set)))
    return out
