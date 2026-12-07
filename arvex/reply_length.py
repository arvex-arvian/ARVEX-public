"""How long ARVEX's spoken answers are, set by voice and kept across restarts (#795).

Three levels: `brief` (one sentence), `normal` (one to three, the default) and `more` (up to five).
The choice is saved in data/reply_length.json. A missing or broken file means normal. `Brain.system`
swaps one line of the system prompt for the chosen level, so the same level always gives the same
prompt and prompt caching holds.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .config import PROJECT_ROOT

log = logging.getLogger(__name__)

BRIEF, NORMAL, MORE = "brief", "normal", "more"
LEVELS = (BRIEF, NORMAL, MORE)
DEFAULT_PATH = PROJECT_ROOT / "data" / "reply_length.json"


class ReplyLength:
    """The chosen level, saved to `path` so a spoken choice lasts across restarts."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.level = NORMAL
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("The saved reply length in %s can't be read; using normal.", self.path.name)
            return
        if isinstance(data, dict) and data.get("level") in LEVELS:
            self.level = data["level"]

    def set(self, level: str) -> tuple[bool, bool]:
        """Switch and save: (changed, saved). Unchanged when it was already that level."""
        if level not in LEVELS:
            raise ValueError(f"unknown reply length {level!r}")
        if self.level == level:
            return False, True
        self.level = level
        return True, self._save()

    def _save(self) -> bool:
        if self.path is None:
            return True
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"level": self.level}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Couldn't save the reply length (%s); it lasts until ARVEX restarts.", type(exc).__name__)
            return False
        return True


_current: ReplyLength | None = None


def current() -> ReplyLength:
    """The setting ARVEX uses, loaded on first use."""
    global _current
    if _current is None:
        _current = ReplyLength(DEFAULT_PATH)
    return _current
