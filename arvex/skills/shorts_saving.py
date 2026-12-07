"""`ShortsSaveMixin`: the Shorts skill's file work (saving versions, finding the latest script, reading it back),
moved out of `shorts.py` (#1745). A plain class; `ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime
from pathlib import Path

from .shorts_parsing import parse_reply
from .shorts_render import _flag_line, _write_atomic, new_folder, render_markdown, slugify
from .shorts_said import FOLDER_RE, SAID_NO_SCRIPT, SAID_READ_INTRO, SAID_READ_QUESTION
from .shorts_script import Script

log = logging.getLogger("arvex.skills.shorts")  # the old logger name, from before the split (#1745)


class ShortsSaveMixin:
    # --- files (run in a thread) ---

    def _save_new(self, script: Script, notes: list[str]) -> Path:
        folder = new_folder(self.shorts_root, self.clock().date(), slugify(script.topic))
        self._write_version(folder, script, notes, version=1, created=self.clock())
        return folder

    def _write_version(self, folder: Path, script: Script, notes: list[str], version: int, created: datetime) -> None:
        _write_atomic(folder / "script.json", json.dumps(script.to_json(), indent=2, ensure_ascii=False))
        _write_atomic(folder / "script.md", render_markdown(script, notes))
        meta = {"topic": script.topic, "created": created.isoformat(timespec="seconds"),
                "words": script.words(), "version": version, "idea_id": None}
        if (folder / "meta.json").exists():
            try:
                old = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
                meta["created"], meta["idea_id"] = old.get("created", meta["created"]), old.get("idea_id")
            except (OSError, ValueError):
                pass
        _write_atomic(folder / "meta.json", json.dumps(meta, indent=2))
        _write_atomic(self.shorts_root / "latest.json", json.dumps({"folder": folder.name}))

    def _save_shorter(self, folder: Path, script: Script, notes: list[str]) -> None:
        n = 1
        while (folder / f"script.v{n}.json").exists() or (folder / f"script.v{n}.md").exists():
            n += 1
        for ext in ("json", "md"):
            if (folder / f"script.{ext}").exists():
                shutil.copy2(folder / f"script.{ext}", folder / f"script.v{n}.{ext}")
        version = 2
        try:
            version = int(json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("version", 1)) + 1
        except (OSError, ValueError, TypeError):
            pass
        self._write_version(folder, script, notes, version=version, created=self.clock())

    def _script_in(self, folder: Path) -> tuple[Path | None, Script | None]:
        """`folder` and its script, or (None, None) when it isn't a Short folder under the Shorts root."""
        if not (FOLDER_RE.match(folder.name) and folder.resolve().is_relative_to(self.shorts_root.resolve())):
            return None, None
        data = json.loads((folder / "script.json").read_text(encoding="utf-8"))
        return folder, parse_reply(json.dumps(data), str(data.get("topic", "")))

    def _latest(self) -> tuple[Path | None, Script | None]:
        """The most recent script's folder and contents, or (None, None) when there is none."""
        root = self.shorts_root
        if not root.is_dir():
            return None, None
        candidates: list[Path] = []
        try:
            name = json.loads((root / "latest.json").read_text(encoding="utf-8")).get("folder")
            if isinstance(name, str) and FOLDER_RE.match(name):
                candidates.append(root / name)
        except (OSError, ValueError, AttributeError):
            pass
        if not candidates or not (candidates[0] / "script.json").is_file():
            candidates = [c for _, c in sorted(self._by_created(root), reverse=True)]
        for folder in candidates:
            if not folder.resolve().is_relative_to(root.resolve()):
                continue
            try:
                data = json.loads((folder / "script.json").read_text(encoding="utf-8"))
                return folder, parse_reply(json.dumps(data), str(data.get("topic", "")))
            except (OSError, ValueError, AttributeError):
                continue
        return None, None

    @staticmethod
    def _by_created(root: Path) -> list[tuple[str, Path]]:
        found = []
        for folder in root.iterdir():
            if not (folder.is_dir() and FOLDER_RE.match(folder.name)):
                continue
            try:
                created = json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("created")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(created, str):
                found.append((created, folder))
        return found

    def _read_back(self) -> list[str]:
        try:
            _, script = self._latest()
        except OSError as exc:
            log.warning("Could not read the latest Short script (%s)", type(exc).__name__)
            script = None
        if script is None:
            return [SAID_NO_SCRIPT]
        spoken = script.spoken()
        if script.is_dialogue and len(script.speakers) == len(spoken):  # who says each line, before the line
            spoken = [f"{who}: {line}" for who, line in zip(script.speakers, spoken, strict=True)]
        pieces = [SAID_READ_INTRO, *spoken]
        flag = _flag_line(script) if script.unsourced() else ""
        if flag:
            pieces.append(flag)
        if script.question:  # last, so it can be checked by ear (#1305)
            pieces.append(SAID_READ_QUESTION.format(question=script.question))
        return pieces
