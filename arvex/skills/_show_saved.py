"""The wake show's switches as said and saved (`data/room_show.json`), and whether the joined show is on."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from ..config import PROJECT_ROOT
from ._show_wire import link_settings

SETTINGS_FILE = PROJECT_ROOT / "data" / "room_show.json"


def read_saved(path: Path) -> dict[str, bool]:
    """The switches saved by voice; a missing or broken file means "nothing saved"."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if k in ("scenes", "desk") and isinstance(v, bool)} \
        if isinstance(data, dict) else {}


def joined_show_on(env: Mapping[str, str], saved_file: Path | None = None) -> bool:
    """The wake show plays on both laptops: a working `ARVEX_SHOW_ROLE` and the wake show switched on (said, else
    `ARVEX_SCENES`). Then the route places the face (#1961, `arvex/startup/face_route.py`)."""
    if link_settings(env)[0] is None:
        return False
    scenes = read_saved(saved_file or SETTINGS_FILE).get("scenes")
    return scenes if scenes is not None else env.get("ARVEX_SCENES", "").strip().lower() in {"1", "true", "yes", "on"}
