"""The post-upload check's saved state (#1101), moved out of `postcheck.py` (#1766).

Result per Short in `<folder>/postcheck.json`: `ok` is final; `failed` is checked again for 48 hours so a fix made
in Studio turns it to `ok`; `unreached` (offline, 5xx, sign-in expired) is tried again next run. A YouTube error
never wipes a saved `failed`: it stays, with its items and the error as its note.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .plan import ShortFolder
from .postcheck_model import FILE, GRACE, SIGN_IN_FILE, WINDOW, Item, Planned, Result, _read_json, _when, log
from .upload import UPLOADED, channel_of


def _save(folder: Path, result: Result) -> None:
    data = {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "result": result.result,
            "note": result.note, "pushed": result.pushed,
            "items": [{"id": i.id, "ok": i.ok, "note": i.note} for i in result.items]}
    tmp = folder / (FILE + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, folder / FILE)


def _saved(folder: Path) -> dict | None:
    data = _read_json(folder / FILE)
    return data if isinstance(data, dict) and data.get("result") in ("ok", "failed", "unreached") else None


def _result(folder: ShortFolder, p: Planned | None, record: dict, saved: dict | None, fresh: bool = False) -> Result:
    items = tuple(Item(str(i.get("id")), bool(i.get("ok")), str(i.get("note") or ""))
                  for i in (saved or {}).get("items") or [] if isinstance(i, dict))
    title = (p.title if p else str(record.get("title") or folder.path.name)).removesuffix(" #Shorts")
    return Result(folder.path.name, channel_of(folder), title, _when(record.get("publish_at")) or datetime.min.replace(
        tzinfo=timezone.utc), (saved or {}).get("result", "unreached"), items, str((saved or {}).get("note") or ""),
        bool((saved or {}).get("pushed")), p.question if p else None, fresh)


def _not_reached(folder: ShortFolder, p: Planned, record: dict, saved: dict | None, note: str) -> Result:
    """The result when YouTube can't be asked: a saved `failed` stays as it is, with `note` added."""
    if saved and saved["result"] == "failed":
        return _result(folder, p, record, saved | {"note": note})
    return Result(folder.path.name, channel_of(folder), p.title.removesuffix(" #Shorts"), p.publish_at, "unreached",
                  (), note, bool(saved and saved.get("pushed")), p.question, True)


def uploads(root: Path, now: datetime) -> list[tuple[ShortFolder, dict]]:
    """Uploaded Shorts that went public no more than WINDOW ago and at least GRACE ago, oldest first."""
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and (p / UPLOADED).is_file())
    except OSError:
        return []
    out = []
    for path in folders:
        record = _read_json(path / UPLOADED)
        at = _when(record.get("publish_at")) if isinstance(record, dict) else None
        if isinstance(record, dict) and at is not None and GRACE <= now - at <= WINDOW + GRACE:
            out.append((ShortFolder(path), record))
    return out


def mark_pushed(root: Path, result: Result) -> None:
    saved = _saved(root / result.folder)
    if saved is not None:
        saved["pushed"] = True
        tmp = root / result.folder / (FILE + ".tmp")
        tmp.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        os.replace(tmp, root / result.folder / FILE)


def first_sign_in_note_today(root: Path, now: datetime) -> bool:
    """True once a day: the "sign in again" push is one per day, not one per Short."""
    path = root / SIGN_IN_FILE
    today = now.date().isoformat()
    if _read_json(path) == {"day": today}:
        return False
    try:
        path.write_text(json.dumps({"day": today}), encoding="utf-8")
    except OSError:
        log.warning("post check: could not save the sign-in note day")
    return True
