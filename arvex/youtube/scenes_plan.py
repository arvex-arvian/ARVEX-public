"""When a long video's scene moves and what it shows (#1114), moved out of `scenes.py` (#1768).

Pure: the motion windows, the frame times and how long each frame is held, and the data a template gets.
`scenes.py` imports every name back, so `from arvex.youtube.scenes import X` keeps working.
"""

from __future__ import annotations

from typing import Any

from .longscript import chapters_of
from .longvoice import ENTRANCE, EXIT, REVEAL, ChapterTime

WIDTH, HEIGHT, FPS = 1920, 1080, 30


def plan_windows(seconds: float, reveals: tuple[float, ...] | list[float] = ()) -> list[tuple[int, int]]:
    """The motion windows of a scene in milliseconds: the entrance from 0, each reveal, the exit at the end.
    Sorted, merged where they touch, and never past the end."""
    end = round(seconds * 1000)
    raw = [(0, round(ENTRANCE * 1000))]
    raw += [(round(r * 1000), round((r + REVEAL) * 1000)) for r in reveals]
    raw.append((end - round(EXIT * 1000), end))
    merged: list[tuple[int, int]] = []
    for a, b in sorted(raw):
        a, b = max(0, min(a, end)), max(0, min(b, end))
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def frame_times(windows: list[tuple[int, int]], seconds: float) -> list[float]:
    """The milliseconds at which a frame is taken: every 1/30 s inside each window and at its end, but none at or
    after the end of the scene (that frame would last no time at all)."""
    step, end = 1000 / FPS, seconds * 1000
    times: list[float] = []
    for a, b in windows:
        t = float(a)
        while t < b:
            times.append(t)
            t += step
        times.append(float(b))
    return sorted(dict.fromkeys(t for t in times if t < end - 1))


def frame_durations(times: list[float], seconds: float) -> list[float]:
    """How long each frame is shown, in seconds: until the next frame, the last one until the scene ends. A frame
    at the end of a window is therefore held through the quiet part up to the next window."""
    ends = [*times[1:], seconds * 1000]
    return [max(0.0, (e - t) / 1000) for t, e in zip(times, ends, strict=True)]


def scene_data(script: dict, chapter: ChapterTime) -> dict:
    """What the template shows for one chapter: only the known fields of its kind, as plain strings and lists, plus
    the numbers the layout needs and the animation timing. Never anything else from the script."""
    chapters = chapters_of(script)
    mine = chapters[chapter.n] if 0 <= chapter.n < len(chapters) else {}
    raw = mine.get("data") if isinstance(mine.get("data"), dict) else {}
    keep = {"title": ("title", "kicker"), "tool": ("name", "what", "free_plan", "site"),
            "steps": ("heading",), "outro": ("line",)}[chapter.kind]
    data: dict[str, Any] = {k: str(raw.get(k) or "") for k in keep}
    if chapter.kind == "steps":
        data["steps"] = [str(s) for s in raw.get("steps", []) if isinstance(s, str)]
    if chapter.kind == "outro":
        data["recap"] = [str(s) for s in raw.get("recap", []) if isinstance(s, str)]
    tools = [c for c in chapters if c.get("kind") == "tool"]
    shown = sum(1 for c in chapters[:chapter.n + 1] if c.get("kind") == "tool")
    data["position"] = {"chapter": chapter.n + 1, "chapters": len(chapters), "tool": shown, "tools": len(tools),
                        "n": raw.get("n") if isinstance(raw.get("n"), int) else shown}
    data["timing"] = {"reveals": [round(r * 1000) for r in chapter.reveals],
                      "exitAt": round((chapter.seconds - EXIT) * 1000), "seconds": round(chapter.seconds, 3)}
    return data
