"""The files of a raw-clips edit (#2083): the inbox, the "already edited" check and the Short folder it writes.

`data/youtube/raw-inbox/` is read only: nothing here writes, moves or deletes a clip. The Short folder is an ordinary
one (`script.json` with `kind: "raw"`, `script.md`, `meta.json`, `credits.json`, `words.json`), so the preview page,
the review and the approval before upload work on it unchanged.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from .cut_model import RATE, _read_json, _write_atomic
from .plan import SCRIPT, ShortFolder
from .words import WORDS_JSON, Word, to_json, write_words

SUFFIXES = (".mp4", ".mov")
MAX_CLIPS = 10
SETTLE_SECONDS = 5.0  # a clip changed this recently may still be copying in
TITLE_MAX = 60
KIND = "raw"


class RawEditError(Exception):
    """No edit was made. The message is short and safe to say aloud (never a file name or transcript)."""


def inbox_root(shorts_root: Path) -> Path:
    """`data/youtube/raw-inbox`, next to `shorts/`."""
    return shorts_root.parent / "raw-inbox"


def find_clips(inbox: Path, now: float) -> list[Path]:
    """The .mp4/.mov files in `inbox` (not in subfolders), oldest first by file time. Empty files, symlinks and files
    changed in the last SETTLE_SECONDS before `now` (epoch seconds) are left out. The edit uses the first MAX_CLIPS
    and says so when there are more."""
    found: list[tuple[int, Path]] = []
    try:
        entries = list(inbox.iterdir())
    except OSError:
        return []
    for path in entries:
        try:
            if path.suffix.lower() not in SUFFIXES or path.is_symlink() or not path.is_file():
                continue
            st = path.stat()
        except OSError:
            continue
        if st.st_size > 0 and now - st.st_mtime >= SETTLE_SECONDS:
            found.append((st.st_mtime_ns, path))
    return [p for _, p in sorted(found, key=lambda t: (t[0], t[1].name))]


def fingerprint(clips: list[Path]) -> list[dict]:
    """What `script.json` keeps of the clips (`raw_from`), so the same set isn't edited twice. Raises OSError."""
    out = []
    for clip in clips:
        st = clip.stat()
        out.append({"name": clip.name, "size": st.st_size, "mtime_ns": st.st_mtime_ns})
    return out


def already_edited(shorts_root: Path, raw_from: list[dict]) -> ShortFolder | None:
    """The newest Short folder edited from exactly these clips, or None."""
    try:
        folders = sorted((p for p in shorts_root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    except OSError:
        return None
    for folder in folders:
        data = _read_json(folder / "script.json")
        if isinstance(data, dict) and data.get("kind") == KIND and data.get("raw_from") == raw_from:
            return ShortFolder(folder)
    return None


def new_folder(root: Path, day: date) -> Path:
    base = f"{day.isoformat()}-raw-edit"
    for n in range(1, 100):
        path = root / (base if n == 1 else f"{base}-{n}")
        try:
            path.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            continue
        return path
    raise RawEditError("I couldn't make a folder for the edit, sir.")


def title_of(lines: list[str]) -> str:
    """The first spoken sentence, at most TITLE_MAX characters: a draft title Dilshan changes on the preview page."""
    first = " ".join(lines[0].split()) if lines else ""
    if len(first) > TITLE_MAX:
        first = first[:TITLE_MAX].rsplit(" ", 1)[0] or first[:TITLE_MAX]
    return first or "My raw edit"


def save(folder: Path, shorts_root: Path, lines: list[str], words: list[Word], seconds: float,
         raw_from: list[dict], now: datetime) -> None:
    """Write the Short's text files and `latest.json`. The hook is empty and not on screen: every word is spoken."""
    title = title_of(lines)
    script = {"topic": title, "hook": "", "point": lines, "end_line": "", "shots": [], "speakers": [], "facts": [],
              "template": None, "shot_seconds": None, "title": title, "kind": KIND, "hook_on_screen": False,
              "raw_from": raw_from}
    _write_atomic(folder / "script.json", json.dumps(script, indent=2, ensure_ascii=False))
    body = "\n".join(f"- {line}" for line in lines)
    _write_atomic(folder / SCRIPT, f"# {title}\n\nEdited from {len(raw_from)} raw clips.\n\n{body}\n")
    _write_atomic(folder / "credits.json", "[]")
    meta = {"topic": title, "created": now.isoformat(timespec="seconds"), "words": len(words), "version": 1,
            "idea_id": None}
    _write_atomic(folder / "meta.json", json.dumps(meta, indent=2))
    write_words(folder / WORDS_JSON, to_json(folder.name, "raw clips", "whisper", seconds, RATE, False, words))
    _write_atomic(shorts_root / "latest.json", json.dumps({"folder": folder.name}))
