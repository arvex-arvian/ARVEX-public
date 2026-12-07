"""Publish check results (#1102): the result types and the saved `<runsheet>.check.json` files.

Split out of `check.py` (#1743). `ok` is final until the weekly re-check (WEEKLY after it was checked); `failed`
is checked again every run; `unreached` is tried again next run, a hand-check item once a week.
"""

from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .runsheet import all_sheets

WEEKLY = timedelta(days=7)
PUSH_MAX = 300
MAX_AT_ONCE = 3
HAND = "check by hand"
PHRASES = {
    "runsheet": "runsheet field missing", "live": "page not live", "title": "title differs",
    "price": "price differs", "description": "description differs", "tags": "tags differ",
    "images": "images missing", "ai_disclosure": "no AI disclosure", "links": "link broken",
    "extras": "extra missing", "uncheckable": "can't be checked from the public page",
}


@dataclass(frozen=True)
class Item:
    id: str
    ok: bool
    note: str = ""


@dataclass(frozen=True)
class Result:
    platform: str
    id: str
    title: str
    result: str  # "ok" | "failed" | "unreached"
    items: tuple[Item, ...] = ()
    note: str = ""  # why the page wasn't reached in the last try (also on a `failed` kept from an earlier check)
    pushed: bool = False
    checked_at: datetime | None = None
    fresh: bool = False  # checked in this run, not read from the saved file

    @property
    def failed(self) -> list[Item]:
        return [i for i in self.items if not i.ok]

    @property
    def name(self) -> str:
        return self.platform.capitalize()

    @property
    def by_hand(self) -> bool:
        return self.result == "unreached" and self.note == HAND

    @property
    def stale(self) -> bool:
        return self.result == "unreached" or bool(self.note)


# ---- saved state ----

def _check_path(root: Path, platform: str, id: str) -> Path:
    return root / platform / f"{id}.check.json"


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("result") in ("ok", "failed", "unreached") else None


def _when(value: object) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else None


def _from_saved(platform: str, id: str, title: str, saved: dict | None, fresh: bool = False) -> Result:
    items = tuple(Item(str(i.get("id")), bool(i.get("ok")), str(i.get("note") or ""))
                  for i in (saved or {}).get("items") or [] if isinstance(i, dict))
    return Result(platform, id, title, (saved or {}).get("result", "unreached"), items,
                  str(saved.get("note") or "") if saved else "not checked yet",
                  bool((saved or {}).get("pushed")), _when((saved or {}).get("checked_at")), fresh)


def _save(root: Path, result: Result, now: datetime) -> None:
    path = _check_path(root, result.platform, result.id)
    data = {"checked_at": now.isoformat(timespec="seconds"), "result": result.result, "note": result.note,
            "title": result.title, "pushed": result.pushed,
            "items": [{"id": i.id, "ok": i.ok, "note": i.note} for i in result.items]}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def mark_pushed(root: Path, result: Result) -> None:
    path = _check_path(root, result.platform, result.id)
    saved = _read(path)
    if saved is None:  # a broken runsheet has no check file yet: write one so the push is not repeated hourly
        _save(root, dataclasses.replace(result, pushed=True), datetime.now().astimezone())
        return
    saved["pushed"] = True
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def saved_results(root: Path) -> list[Result]:
    """The last saved result of each item, with no network. An item never checked is `unreached`."""
    out = []
    for path, sheet, error in all_sheets(root):
        platform = path.parent.name
        if sheet is None:
            out.append(Result(platform, path.stem, path.stem, "failed", (Item("runsheet", False, error),)))
            continue
        out.append(_from_saved(sheet.platform, sheet.id, sheet.title, _read(_check_path(root, platform, sheet.id))))
    return out


def _due(saved: dict | None, now: datetime) -> bool:
    if saved is None or saved["result"] == "failed":
        return True
    at = _when(saved.get("checked_at"))
    settled = saved["result"] == "ok" or saved.get("note") == HAND  # a hand-check item isn't re-tried hourly
    return not settled or at is None or now - at >= WEEKLY
