"""A storyboard's shots (#1064), moved out of `storyboard.py` (#1768): checking, building and reading them.

Pure: no files, no network. `storyboard.py` imports every name back, so `from arvex.youtube.storyboard import X`
keeps working.
"""

from __future__ import annotations

from . import shotlist
from .policy import RuleBreak, content_problems

STILLS = "storyboard"
VERSION = 1
MAX_SHOTS = shotlist.MAX_SHOTS  # 20
MAX_TEXT = shotlist.MAX_TEXT  # 300 characters per line or prompt field
TITLE_MAX = 60  # the same as review.OPTION_TITLE_MAX
SECONDS = (4, 6, 8)  # the clip lengths Veo makes
VEO_FIELDS = ("subject", "camera", "motion")


def _text(value: object, limit: int = MAX_TEXT) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def seconds_of(value: object) -> int:
    """The Veo clip length nearest `value`, from SECONDS; 8 for anything that isn't a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return SECONDS[-1]
    return min(SECONDS, key=lambda s: (abs(s - value), -s))


def veo_of(raw: object) -> dict | None:
    """One shot's Veo prompt as `{"subject", "camera", "motion", "seconds"}`, each text capped, or None when a
    field is missing or blank."""
    if not isinstance(raw, dict):
        return None
    veo: dict = {k: _text(raw.get(k)) for k in VEO_FIELDS}
    if not all(veo.values()):
        return None
    veo["seconds"] = seconds_of(raw.get("seconds"))
    return veo


def prompt_text(veo: dict) -> str:
    """The prompt as one line, the way the phone shows it and the clip step will hand it to Veo."""
    return f"{veo['subject']}. Camera: {veo['camera']}. {veo['motion']}. About {veo['seconds']} seconds."


def veo_problems(raw: object, lines: int) -> list[str]:
    """What keeps the model's `veo` list from making a storyboard for `lines` spoken lines: the count or a missing
    field. Empty when `build` can use it (the channel rules are `rule_breaks`)."""
    if not isinstance(raw, list):
        return ["veo must be a list with one subject, camera and motion per spoken line"]
    found: list[str] = []
    if len(raw) != lines:
        found.append(f"{len(raw)} veo prompts for {lines} spoken lines, need one each")
    for i, item in enumerate(raw, 1):
        if veo_of(item) is None:
            found.append(f"veo prompt {i} needs a subject, a camera and a motion")
    return found


def rule_breaks(raw: object, banned: list[str]) -> list[RuleBreak]:
    """The channel rules (no real accounts, no money promises) on the prompts' text; speakers are the script's."""
    texts = [v.get(k) for v in raw if isinstance(v, dict) for k in VEO_FIELDS] if isinstance(raw, list) else []
    return content_problems(texts, [], banned)


def spoken_lines(script: dict) -> list[str]:
    """hook, each point line, end_line: the order shots follow."""
    point = script.get("point") if isinstance(script.get("point"), list) else []
    return [line for line in (script.get("hook"), *point, script.get("end_line")) if isinstance(line, str)]


def still_name(n: int) -> str:
    return f"{STILLS}/shot-{n:02d}.png"


def build(script: dict, veo: list, title: object = None) -> tuple[dict, bool]:
    """The storyboard for a saved script (`Script.to_json()`), one shot per spoken line, and whether it was cut
    at MAX_SHOTS. `veo` must already pass `veo_problems`."""
    lines = spoken_lines(script)
    speakers = script.get("speakers") if isinstance(script.get("speakers"), list) else []
    shots = []
    for i, line in enumerate(lines[:MAX_SHOTS]):
        n = i + 1
        speaker = speakers[i] if i < len(speakers) and isinstance(speakers[i], str) else ""
        shots.append({"n": n, "line": _text(line), "speaker": speaker[:40], "veo": veo_of(veo[i]),
                      "still": still_name(n)})
    board = {"version": VERSION, "channel": script.get("channel") if isinstance(script.get("channel"), str) else None,
             "topic": _text(script.get("topic"), 120), "title": _text(title, TITLE_MAX) or None, "shots": shots}
    return board, len(lines) > MAX_SHOTS


def shots_of(board: object) -> list[dict]:
    """The usable shots of a board as read from disk (hand edits included), in order, at most MAX_SHOTS. A shot
    keeps its place in the file as its `n`, so a broken shot leaves a gap instead of moving the later shots onto
    other script lines and stills."""
    raw = board.get("shots") if isinstance(board, dict) else None
    if not isinstance(raw, list):
        return []
    shots = []
    for i, item in enumerate(raw[:MAX_SHOTS], 1):
        if not isinstance(item, dict):
            continue
        veo = veo_of(item.get("veo"))
        line = _text(item.get("line"))
        if line and veo is not None:
            shots.append({"n": i, "line": line, "speaker": _text(item.get("speaker"), 40), "veo": veo})
    return shots


def lines_up(board: object, script: object) -> bool:
    """Every shot in the board is usable and shot N is still the script's spoken line N, so a change can map one
    onto the other. False after a hand edit that broke, added or removed a shot or a line."""
    raw = board.get("shots") if isinstance(board, dict) else None
    if not isinstance(raw, list) or not isinstance(script, dict):
        return False
    return len(shots_of(board)) == len(raw) == min(len(spoken_lines(script)), MAX_SHOTS)


def with_line(script: dict, n: int, line: str) -> dict:
    """A copy of `script` (`Script.to_json()`) with spoken line `n` replaced: 1 is the hook, the last is the end
    line. ValueError when there is no line `n`."""
    point = list(script["point"]) if isinstance(script.get("point"), list) else []
    changed = {**script, "point": point}
    if n == 1:
        changed["hook"] = line
    elif 2 <= n <= len(point) + 1:
        point[n - 2] = line
    elif n == len(point) + 2:
        changed["end_line"] = line
    else:
        raise ValueError("no such line")
    return changed
