"""Reading a saved storyboard and its OK (#1064), moved out of `storyboard.py` (#1768).

The files, the fingerprint, the state and the gate, the newest Short with a storyboard, its stills and what the
phone shows. Reads only, standard library only. `storyboard.py` imports every name back, so
`from arvex.youtube.storyboard import X` keeps working.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .plan import ShortFolder
from .storyboard_shots import MAX_SHOTS, STILLS, prompt_text, shots_of, still_name

BOARD = "storyboard.json"
OK = "storyboard_ok.json"
SCRIPT = "script.json"
STILL_MAX = 5 * 1024 * 1024  # a drawn still is well under 1 MB; bigger is refused, not served
FOLDER_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$")  # the same names as skills/shorts.py makes
_HEX = re.compile(r"^[0-9a-f]{64}$")


def _read(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_atomic(path: Path, data: object) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)  # a crash mid-write keeps the old file


def _write_atomic_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read(folder: ShortFolder) -> dict | None:
    """The saved storyboard, or None when there is none or it has no usable shot."""
    board = _read(folder.path / BOARD)
    return board if isinstance(board, dict) and shots_of(board) else None


def fingerprint(folder: ShortFolder) -> str:
    """Changes when `storyboard.json` or `script.json` changes by even one byte."""
    h = hashlib.sha256()
    for name in (BOARD, SCRIPT):
        try:
            h.update(name.encode() + b"\0" + (folder.path / name).read_bytes() + b"\0")
        except OSError:
            h.update(name.encode() + b"\0-\0")
    return h.hexdigest()


def _ok_print(folder: ShortFolder) -> str | None:
    data = _read(folder.path / OK)
    value = data.get("fingerprint") if isinstance(data, dict) else None
    return value if isinstance(value, str) and _HEX.fullmatch(value) else None


def state(folder: ShortFolder) -> str:
    """"none" (no usable storyboard), "waiting" (no OK yet), "approved", or "stale" (changed since the OK)."""
    if read(folder) is None:
        return "none"
    ok = _ok_print(folder)
    if ok is None:
        return "waiting"
    return "approved" if ok == fingerprint(folder) else "stale"


def storyboard_approved(folder: ShortFolder) -> bool:
    """Dilshan OK'd this storyboard and neither it nor the script changed since. The clip step calls this right
    before every clip, and spends nothing when it is False."""
    return state(folder) == "approved"


def latest(root: Path) -> ShortFolder | None:
    """The newest Short under `root` with a storyboard, by when it was written (`meta.json`), then by name."""
    found: list[tuple[str, str, Path]] = []
    try:
        folders = [p for p in root.iterdir() if p.is_dir() and FOLDER_RE.fullmatch(p.name) and (p / BOARD).is_file()]
    except OSError:
        return None
    for path in folders:
        meta = _read(path / "meta.json")
        created = meta.get("created") if isinstance(meta, dict) else None
        found.append((created if isinstance(created, str) else "", path.name, path))
    return ShortFolder(max(found)[2]) if found else None


def still_file(folder: ShortFolder, n: int) -> Path | None:
    """Shot `n`'s still when it is a real file inside the Short's storyboard folder and not too big, else None."""
    if not 1 <= n <= MAX_SHOTS:
        return None
    path = folder.path / still_name(n)
    try:
        if path.is_symlink() or not path.is_file() or path.resolve().parent != (folder.path / STILLS).resolve():
            return None
        return path if 0 < path.stat().st_size <= STILL_MAX else None
    except OSError:
        return None


def preview_of(folder: ShortFolder) -> dict | None:
    """What the phone shows of the storyboard, or None when the Short has none. The fingerprint goes back with
    the OK tap, so a tap on a page that is out of date saves nothing."""
    board = read(folder)
    if board is None:
        return None
    ok = _ok_print(folder)
    now = fingerprint(folder)
    return {"state": "waiting" if ok is None else "approved" if ok == now else "stale", "fingerprint": now,
            "shots": [{"n": s["n"], "line": s["line"], "prompt": prompt_text(s["veo"]),
                       "still": still_file(folder, s["n"]) is not None} for s in shots_of(board)]}
