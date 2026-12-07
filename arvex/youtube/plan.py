"""A Short's folder under `data/youtube/shorts/<date>-<slug>/` and the per-line choices saved in `visuals/plan.json`."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from .shotlist import KINDS

log = logging.getLogger(__name__)

SCRIPT = "script.md"


@dataclass(frozen=True)
class ShortFolder:
    path: Path

    @classmethod
    def latest(cls, root: Path) -> ShortFolder | None:
        """The newest `<date>-<slug>` folder under `root` that has a script.md, or None."""
        try:
            folders = sorted((p for p in root.iterdir() if p.is_dir() and (p / SCRIPT).is_file()),
                             key=lambda p: p.name)
        except OSError:
            return None
        return cls(folders[-1]) if folders else None

    @property
    def script(self) -> Path:
        return self.path / SCRIPT

    @property
    def visuals(self) -> Path:
        return self.path / "visuals"

    @property
    def raw(self) -> Path:
        return self.visuals / ".raw"

    def clip(self, n: int, kind: str) -> Path:
        return self.visuals / f"line-{n}-{kind}.mp4"

    def read_script(self) -> str:
        return self.script.read_text(encoding="utf-8")


class Overrides:
    """"Use stock for line 3": saved so it survives a restart."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.kinds: dict[int, str] = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            log.warning("Couldn't read %s; line choices start fresh.", path.name)
            return
        if isinstance(data, dict):
            for key, kind in data.items():
                if str(key).isdigit() and kind in KINDS:
                    self.kinds[int(key)] = kind

    def set(self, n: int, kind: str) -> None:
        self.kinds[n] = kind
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({str(k): v for k, v in sorted(self.kinds.items())}), encoding="utf-8")
        os.replace(tmp, self.path)  # a crash mid-write keeps the old choices
