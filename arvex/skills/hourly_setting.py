"""The hourly time skill's on/off setting, saved in `hourly.json` next to `arvex.db` (#794).

Moved out of `hourly.py` (#1752); `from arvex.skills.hourly import HourlySetting` still works.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


class HourlySetting:
    """Whether ARVEX announces the hour, saved to `saved_path` so it lasts across restarts."""

    def __init__(self, saved_path: Path | None = None) -> None:
        self.saved_path = saved_path
        self.on = False
        if saved_path is None or not saved_path.is_file():
            return
        try:
            data = json.loads(saved_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and isinstance(data.get("on"), bool):
            self.on = data["on"]
        else:
            log.warning("The saved hourly time setting in %s can't be read; it is off.", saved_path.name)

    def save(self) -> None:
        """Write the setting. Never raises: a failure lasts until ARVEX restarts."""
        if self.saved_path is None:
            return
        tmp = self.saved_path.with_name(self.saved_path.name + ".tmp")
        try:
            self.saved_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"on": self.on}), encoding="utf-8")
            os.replace(tmp, self.saved_path)
        except OSError as exc:
            log.warning("Couldn't save the hourly time setting (%s); it lasts until ARVEX restarts.",
                        type(exc).__name__)
