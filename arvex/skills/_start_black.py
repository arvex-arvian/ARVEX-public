"""The black put up at the click, before ARVEX has loaded (`arvex_black.py`, outside ARVEX on both PCs): ARVEX ends it
by writing its stop file, once its own dark start or the sand covers the screens. Nothing happens when no such black
is up, and the script also ends by itself.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("arvex.room_show")


def stop_file() -> Path:
    return Path(os.environ.get("ARVEX_START_BLACK_STOP") or Path.home() / ".arvex_start_black.stop")


def clear() -> None:
    """End the black from the click; never raises."""
    try:
        stop_file().write_text("stop", encoding="utf-8")
    except OSError as exc:
        log.warning("Room show: couldn't end the black from the click (%s)", type(exc).__name__)
