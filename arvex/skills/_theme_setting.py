"""The saved screen-look theme (#1239): `theme.json` next to arvex.db, as {"theme": "blue-green"} or {"theme": null}.

Written to a temp file and swapped in with `os.replace`, like `heard_setting.py`, so a cut-off write never leaves half
a file. A key that isn't a theme (a renamed one, a hand edit) is logged and ignored: ARVEX starts in its normal
colours. The leading `_` keeps skill discovery from importing this module as a skill.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .. import themes

log = logging.getLogger(__name__)

SAVED_FILE = "theme.json"  # in the data folder next to arvex.db


class ThemeSetting:
    """The theme on screen (None: the normal colours), saved to `saved_path` so it lasts across restarts."""

    def __init__(self, saved_path: Path | None = None) -> None:
        self.saved_path = saved_path
        self.theme: themes.Theme | None = None
        if saved_path is None or not saved_path.is_file():
            return
        try:
            data = json.loads(saved_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("The saved theme in %s can't be read; using the normal colours.", saved_path.name)
            return
        key = data.get("theme") if isinstance(data, dict) else None
        if key is None:
            return
        theme = themes.get(key) if isinstance(key, str) else None
        if theme is None:
            log.warning("The saved theme in %s isn't one ARVEX has; using the normal colours.", saved_path.name)
        self.theme = theme

    def save(self) -> bool:
        """Write the current theme. False when it couldn't be written (it then lasts until ARVEX restarts)."""
        if self.saved_path is None:
            return True
        tmp = self.saved_path.with_name(self.saved_path.name + ".tmp")
        try:
            self.saved_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"theme": self.theme.key if self.theme else None}), encoding="utf-8")
            os.replace(tmp, self.saved_path)
        except OSError as exc:
            log.warning("Couldn't save the theme (%s); it lasts until ARVEX restarts.", type(exc).__name__)
            return False
        return True
