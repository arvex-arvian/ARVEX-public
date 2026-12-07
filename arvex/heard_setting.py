"""The saved 'Did you mean ...?' threshold (#680), moved out of heard.py (#1733).

Import these names from `arvex.heard`, which re-exports them.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger("arvex.heard")  # the logger name it had before the split

SAVED_FILE = "heard_check.json"  # in the data folder next to arvex.db
# 0.45 asked on a third to a half of Dilshan's turns with base.en and his accent (#919). Whisper's score for clear
# accented speech is often 0.35 to 0.45, and actions still need their own yes, so the bar is lower now.
DEFAULT_MIN_CONFIDENCE = 0.35
STEP = 0.05
LOWEST, HIGHEST = 0.2, 0.8  # what "less often" and "more often" can reach


class CheckSetting:
    """How sure speech to text must be before ARVEX acts without asking, saved across restarts."""

    def __init__(self, saved_path: Path | None = None, default: float = DEFAULT_MIN_CONFIDENCE,
                 env_off: bool = False) -> None:
        self.saved_path = saved_path
        self.min_confidence = default
        self.on = True
        self.env_off = env_off  # ARVEX_STT_MIN_CONFIDENCE=0: a hard off that the saved file can't undo
        if saved_path is not None and saved_path.is_file():
            try:
                data = json.loads(saved_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    level = data.get("min_confidence")
                    if isinstance(level, (int, float)) and not isinstance(level, bool):
                        self.min_confidence = min(HIGHEST, max(LOWEST, float(level)))
                    if isinstance(data.get("on"), bool):
                        self.on = data["on"]
            except (OSError, ValueError):
                log.warning("The saved check setting in %s can't be read; ignoring it.", saved_path.name)

    @property
    def active(self) -> bool:
        return self.on and not self.env_off

    def more(self) -> float | None:
        """Check more often. The new level, or None if it was already at the top."""
        return self._move(STEP, HIGHEST)

    def less(self) -> float | None:
        return self._move(-STEP, LOWEST)

    def _move(self, step: float, limit: float) -> float | None:
        level = round(min(HIGHEST, max(LOWEST, self.min_confidence + step)), 2)
        if (step > 0 and self.min_confidence >= limit) or (step < 0 and self.min_confidence <= limit):
            return None
        self.min_confidence = level
        self._save()
        return level

    def set_on(self, on: bool) -> bool:
        """Switch and save. False when it was already that way."""
        if on == self.on:
            return False
        self.on = on
        self._save()
        return True

    def _save(self) -> None:
        if self.saved_path is None:
            return
        tmp = self.saved_path.with_name(self.saved_path.name + ".tmp")
        try:
            self.saved_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"on": self.on, "min_confidence": self.min_confidence}), encoding="utf-8")
            os.replace(tmp, self.saved_path)
        except OSError as exc:
            log.warning("Couldn't save the check setting (%s); it lasts until ARVEX restarts.", exc)
