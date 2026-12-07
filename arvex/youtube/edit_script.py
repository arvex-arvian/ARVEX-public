"""What the edit step reads from a Short's folder, moved out of `edit.py` (#1766): the clips, the spoken lines, a
cut's hook, the style template and speakers in `script.json`, and how long each clip is shown.

Each clip is shown while its line is spoken (looped if it is shorter, cut if it is longer), so line n of the shot
list sits under line n of the voiceover. If the clip count and the line count differ, the voice is split evenly
across the clips instead.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import dialogue, styles
from .edit_captions import _wrap
from .edit_model import _CLIP, CUT_HOOK_SECONDS, CUT_HOOK_WRAP, MIN_LINE, Caption
from .plan import ShortFolder
from .words import Word, script_words


def clips_in(folder: ShortFolder) -> list[Path]:
    """The clips by line number (one per line; the newest kind wins if a line has two)."""
    found: dict[int, Path] = {}
    try:
        paths = sorted(folder.visuals.iterdir(), key=lambda p: p.stat().st_mtime_ns)
    except OSError:
        return []
    for path in paths:
        if (m := _CLIP.match(path.name)) and path.stat().st_size > 0:
            found[int(m.group(1))] = path
    return [found[n] for n in sorted(found)]


def spoken_lines(folder: ShortFolder) -> list[str]:
    try:
        data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    point = data.get("point") if isinstance(data.get("point"), list) else []
    lines = [data.get("hook"), *point, data.get("end_line")]
    return [line for line in lines if isinstance(line, str) and line.strip()]


def is_cut(folder: ShortFolder) -> bool:
    """A Short cut from a long video (#1115): its audio and picture come from the long video, and its hook is
    on-screen text, not spoken."""
    try:
        data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("kind") == "cut" and data.get("hook_on_screen") is True


def is_raw(folder: ShortFolder) -> bool:
    """A Short edited from Dilshan's own raw clips (#2083): one clip for the whole video, all of it spoken."""
    try:
        data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("kind") == "raw"


def hook_caption(folder: ShortFolder, total: float) -> list[Caption]:
    """The hook as on-screen text for the first 2.5 s of a cut, or nothing without one."""
    try:
        data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    hook = data.get("hook") if isinstance(data, dict) else None
    if not isinstance(hook, str) or not hook.strip():
        return []
    return [Caption(0.0, min(CUT_HOOK_SECONDS, total), _wrap(" ".join(hook.split()), CUT_HOOK_WRAP), style="Hook")]


def script_style(folder: ShortFolder) -> tuple[str | None, list[float] | None]:
    """The style template id and shot length saved in `script.json` (#1025); (None, None) for none."""
    try:
        data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    return styles.saved_style(data) if isinstance(data, dict) else (None, None)


def script_speakers(folder: ShortFolder, lines: list[str]) -> list[str] | None:
    """The saved speaker of each spoken line, or None when `script.json` has none or they don't match `lines`
    (a hand edit): a T6 Short then gets plain T1 captions instead of a crash."""
    try:
        data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pairs = dialogue.dialogue_lines(data) if isinstance(data, dict) else []
    if not pairs or len(pairs) != len(lines) or not all(s for s, _ in pairs):
        return None
    return [s for s, _ in pairs]


def line_spans(lines: list[str], words: list[Word], total: float) -> list[tuple[float, float]]:
    """(start, end) of each spoken line: from its first word to the next line's first word (the last to `total`)."""
    starts, i = [], 0
    for line in lines:
        starts.append(words[i].start if i < len(words) else (starts[-1] if starts else 0.0))
        i += len(script_words(line))
    starts[0] = 0.0  # the first clip starts with the video
    ends = [*starts[1:], total]
    return [(s, max(e, s + MIN_LINE)) for s, e in zip(starts, ends, strict=True)]


def even_spans(n: int, total: float) -> list[tuple[float, float]]:
    step = total / n
    return [(i * step, (i + 1) * step) for i in range(n)]
