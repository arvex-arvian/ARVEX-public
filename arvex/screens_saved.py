"""The spoken screen choices kept in screens.json: the mode, the face's, the browser's and the TV's screens.
Moved from screens.py (#1729)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .screens_plan import SCREEN_MODES

log = logging.getLogger("arvex.screens")  # one logger name for the screens, as before


def _read_saved(path: Path | None) -> dict:
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("The saved screens choice in %s can't be read; ignoring it.", path.name)
        return {}
    return data if isinstance(data, dict) else {}


def load_saved(path: Path | None) -> str | None:
    mode = _read_saved(path).get("screens")
    return mode if mode in SCREEN_MODES else None


def load_saved_face(path: Path | None) -> int | None:
    """The screen Dilshan last moved the face to by voice (#236, #237), or None."""
    face = _read_saved(path).get("face")
    return face if isinstance(face, int) and not isinstance(face, bool) and 1 <= face <= 9 else None


def load_saved_browser(path: Path | None) -> list[int]:
    """The screens Dilshan said ARVEX's browser windows use (#1035), in order. Empty when none are saved."""
    saved = _read_saved(path).get("browser")
    if not isinstance(saved, list):
        return []
    return [n for n in saved if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 9][:3]


def load_saved_tv(path: Path | None) -> int | None:
    """The screen Dilshan said is the TV ("screen 5 is the TV", #82), or None."""
    tv = _read_saved(path).get("tv")
    return tv if isinstance(tv, int) and not isinstance(tv, bool) and 1 <= tv <= 9 else None


def save_choice(path: Path | None, mode: str | None = None, face: int | None = None,
                browser: list[int] | None = None, tv: int | None = None) -> None:
    """Keep a spoken choice: the screens mode, the face's screen, the browser's screens or the TV's screen.
    The rest are kept."""
    if path is None:
        return
    data = _read_saved(path)
    if mode is not None:
        data["screens"] = mode
    if face is not None:
        data["face"] = face
    if browser is not None:
        data["browser"] = list(browser)
    if tv is not None:
        data["tv"] = tv
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("Couldn't save the screens choice (%s); it lasts until ARVEX restarts.", exc)
