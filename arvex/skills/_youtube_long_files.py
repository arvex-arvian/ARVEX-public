"""Nova's long video: the draft folders on disk, the chapters line and the job's `Parts`. Split from youtube_long.py
(#1747)."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT
from ..youtube import host
from ..youtube.ffmpeg import Runner
from ..youtube.longscript import Draft
from ..youtube.longvoice import TIMELINE, read_timeline
from ..youtube.plan import ShortFolder
from ..youtube.review import LONG_VIDEO
from ..youtube.scenes import SceneRenderer
from ..youtube.voiceover import Synthesizer
from . import env_str
from ._youtube_long_text import REJECTED, REJECTED_SCRIPT, SAID_NO_LONG, SCRIPT


def long_root() -> Path:
    """Where the drafts go: `ARVEX_YOUTUBE_DIR` (default `data/youtube`) plus `nova/long`. Read when called, so the
    phone server and the skill look in the same place."""
    raw = env_str("ARVEX_YOUTUBE_DIR", "")
    return PROJECT_ROOT / (raw or "data/youtube") / "nova" / "long"


def latest_long(root: Path) -> ShortFolder | None:
    """The newest `<date>-<slug>` folder under `root` that has a script.json (a rejected draft has none), or None."""
    try:
        folders = sorted((p for p in root.iterdir() if p.is_dir() and not p.is_symlink()
                          and (p / SCRIPT).is_file()), key=lambda p: p.name)
    except OSError:
        return None
    return ShortFolder(folders[-1]) if folders else None


def draft_count(root: Path) -> int:
    """Drafts on disk, rejected ones (script renamed) included: their kept voice and scenes still fill DRAFT_CAP."""
    try:
        return sum(1 for p in root.iterdir()
                   if p.is_dir() and ((p / SCRIPT).is_file() or (p / REJECTED_SCRIPT).is_file()))
    except OSError:
        return 0


def _topic_folders(root: Path, slug: str) -> list[Path]:
    """This topic's `<date>-<slug>[-n]` folders, newest first."""
    try:
        names = sorted((p for p in root.iterdir() if p.is_dir() and not p.is_symlink()), key=lambda p: p.name,
                       reverse=True)
    except OSError:
        return []
    return [p for p in names if p.name[11:] == slug or re.fullmatch(re.escape(slug) + r"-\d+", p.name[11:])]


def resumable(root: Path, slug: str) -> Path | None:
    """The newest unfinished folder for this topic (a script, no finished video), so a rerun picks up where the
    failed one stopped instead of starting over. A rejected draft (`script.rejected.json`) is never picked up: its
    voice was too long or too short, so only a fresh script can help."""
    for path in _topic_folders(root, slug):
        if (path / SCRIPT).is_file():
            return None if (path / LONG_VIDEO).is_file() else path
    return None


def last_hint(root: Path, slug: str) -> str:
    """The prompt line left by this topic's newest draft when it was rejected, or "" when the newest draft that had
    a script was not rejected (a finished video, or a folder that stopped for another reason)."""
    for path in _topic_folders(root, slug):
        if (path / SCRIPT).is_file():
            return ""
        if (path / REJECTED_SCRIPT).is_file():
            try:
                data = json.loads((path / REJECTED).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return ""
            hint = data.get("hint") if isinstance(data, dict) else None
            return " ".join(hint.split())[:300] if isinstance(hint, str) else ""
    return ""


def newer(path: Path, than: Path) -> bool:
    """`path` exists and was made after `than` (a missing `than` counts as not older)."""
    try:
        return path.stat().st_mtime_ns >= (than.stat().st_mtime_ns if than.exists() else 0)
    except OSError:
        return False


def _spoken_time(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60} minutes {whole % 60}"


def chapters_line(folder: ShortFolder) -> str:
    try:
        chapters = read_timeline(folder.path / TIMELINE).chapters
    except (OSError, ValueError):
        return SAID_NO_LONG
    parts = [f"{len(chapters)} chapters."]
    for c in chapters:
        when = "Zero" if int(c.start) == 0 else (f"{int(c.start)} seconds" if c.start < 60 else _spoken_time(c.start))
        parts.append(f"{when}, {' '.join(c.title.split())}.")
    parts.append(f"That's all {len(chapters)}.")
    return " ".join(parts)


@dataclass
class Parts:
    """What the job needs from outside, so tests pass fakes: no Claude, no Edge voice, no browser, no ffmpeg."""

    draft: Draft
    edge: Synthesizer
    renderer: SceneRenderer
    runner: Runner
    notify: Callable[[str], Awaitable[object]] | None = None
    overlay: Callable[[Path, Path | None, Path, float], Path] = host.write_overlay  # voice, picture, folder, seconds
