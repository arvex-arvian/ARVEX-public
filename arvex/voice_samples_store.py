"""Where the reading set's recordings live (#1065), split out of arvex/skills/voice_samples.py: the lines, which
have a recording, the next ones to read, saving one and deleting them all. Also read by scripts/voice_finetune.py.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from .accent_record import save_clip
from .accent_score import score
from .audio import SAMPLE_RATE

ROOT = Path(__file__).resolve().parents[1]
LINES_SOURCE = ROOT / "docs" / "voice-reading-set.txt"
FOLDER = "voice-samples"
MANIFEST = "samples.jsonl"
LINES_PER_SESSION = 10


def read_set(folder: Path, source: Path = LINES_SOURCE) -> list[str]:
    """The lines, copied into the folder the first time so Dilshan can edit his own copy."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "lines.txt"
    if not target.exists():
        shutil.copyfile(source, target)
    text = target.read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def recorded(folder: Path) -> set[int]:
    """Line numbers that have a recording."""
    return {int(p.stem) for p in folder.glob("*.wav") if p.stem.isdigit()} if folder.is_dir() else set()


def pick(folder: Path, lines: list[str], count: int = LINES_PER_SESSION) -> list[tuple[int, str]]:
    """The next lines to read: the ones with no recording yet, in order."""
    done = recorded(folder)
    return [(n, t) for n, t in enumerate(lines, start=1) if n not in done][:count]


def save_sample(folder: Path, number: int, text: str, heard: Any, now: float | None = None) -> None:
    """The recording, its line and one manifest row. Three digits, so the 100th line sorts after the 99th."""
    save_clip(folder, number, text, heard.audio, width=3)
    errors, words = score(text, heard.text)
    row = {"n": number, "text": text, "heard": heard.text, "errors": errors, "words": words,
           "seconds": round(heard.audio.size / SAMPLE_RATE, 2), "at": int(now if now is not None else time.time())}
    with open(folder / MANIFEST, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def delete_samples(folder: Path) -> int:
    """Removes the recordings, their lines and the manifest (his edited lines.txt stays). How many were removed."""
    if not folder.is_dir():
        return 0
    count = len(recorded(folder))
    # every numbered file and half-written temp file, whatever its width, so no recording of his voice is left behind
    for path in [*folder.glob("*.wav"), *folder.glob("*.txt"), *folder.glob(".tmp-*")]:
        if path.stem.isdigit() or path.name.startswith(".tmp-"):
            path.unlink(missing_ok=True)
    (folder / MANIFEST).unlink(missing_ok=True)
    return count
