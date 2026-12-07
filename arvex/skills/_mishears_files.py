"""The mishear skill's file work, run in a thread (moved out of `mishears.py`, #1751)."""

from __future__ import annotations

import datetime
import json
import logging
import os
from pathlib import Path

from ..accent import word_pair
from ..stt import load_fixups, load_vocabulary, set_fixup

log = logging.getLogger("arvex.skills.mishears")

SETTING_FILE = "mishears.json"  # {"on": true}: a saved voice choice wins over ARVEX_MISHEAR_LOG
LOG_FILE = "mishears.jsonl"
DECLINED_FILE = "mishears_declined.json"
KEEP = 500  # the newest corrections kept; the file is rewritten once it reaches KEEP + SLACK lines
SLACK = 50


def _key(heard: str, meant: str) -> str:
    return f"{heard.lower()} => {meant.lower()}"


class MishearFiles:
    """The files in the data folder: the setting, the log, the declined offers and the fix-ups."""

    data: Path | None

    @staticmethod
    def _read_json(path: Path):
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, ValueError):
            log.warning("The saved mishear file %s can't be read; ignoring it.", path.name)
            return None

    # --- file work (runs in a thread) -----------------------------------------
    @staticmethod
    def _write_json(path: Path, value) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(value), encoding="utf-8")
        os.replace(tmp, path)

    def _records(self) -> list[dict]:
        path = self.data / LOG_FILE
        if not path.is_file():
            return []
        records = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and all(isinstance(record.get(k), str) for k in ("heard", "meant")):
                records.append(record)
        return records

    def _record(self, heard: str, meant: str) -> tuple[int, tuple[str, str] | None]:
        """Append one correction (text only), keep the newest KEEP, and count how often its word pair occurred."""
        path = self.data / LOG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                 "heard": heard, "meant": meant}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        records = self._records()
        if len(records) >= KEEP + SLACK:
            records = records[-KEEP:]
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
            os.replace(tmp, path)
        pair = word_pair(heard, meant)
        if pair is None:
            return len(records), None
        key = _key(*pair)
        same = sum(1 for r in records if (p := word_pair(r["heard"], r["meant"])) is not None and _key(*p) == key)
        return same, pair

    def _delete(self) -> None:
        for name in (LOG_FILE, DECLINED_FILE):
            (self.data / name).unlink(missing_ok=True)

    def _write_fixup(self, pair: tuple[str, str]) -> tuple[list[str], dict[str, str]]:
        words_path, fixups_path = self.data / "vocabulary.txt", self.data / "fixups.txt"
        set_fixup(fixups_path, pair[0], pair[1])
        return load_vocabulary(words_path), load_fixups(fixups_path)
