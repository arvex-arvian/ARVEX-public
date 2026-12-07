"""The safe Short ids and small file helpers of the phone preview (#1052), split out of `preview.py` (#1767).
`from arvex.youtube.preview import X` still works for every name here."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .plan import ShortFolder

FOLDER_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$")  # the same names as skills/shorts.py makes
NO_CHANNEL = "no channel"  # until slice 1 (#1048) puts `channel` in script.json
SCRIPT = "script.json"


def _read(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_atomic(path: Path, data: object) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def short_folder(root: Path, short_id: object) -> ShortFolder | None:
    """The Short folder `short_id` names directly under `root`, or None for anything else (`..`, a path, a
    symlink, a folder without a script)."""
    if not isinstance(short_id, str) or not FOLDER_RE.fullmatch(short_id):
        return None
    path = root / short_id
    try:
        if path.is_symlink() or not path.is_dir() or path.resolve().parent != root.resolve():
            return None
        if not (path / SCRIPT).is_file() or (path / SCRIPT).is_symlink():
            return None
    except OSError:
        return None
    return ShortFolder(path)


def script_of(folder: ShortFolder) -> dict:
    data = _read(folder.path / SCRIPT)
    return data if isinstance(data, dict) else {}


def channel_of(script: dict) -> str:
    channel = script.get("channel")
    return " ".join(channel.split())[:40] if isinstance(channel, str) and channel.strip() else NO_CHANNEL


def _text(value: object, limit: int = 300) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""
