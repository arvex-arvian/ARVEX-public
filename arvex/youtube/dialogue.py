"""T6, the two-voice dialogue Short (#1108): the cast and voices, and the `{speaker, text}` view of a script.

Data and two small helpers, standard library only. The script's own fields stay the spoken text that every step
reads (`hook`, `point`, `end_line`, with one entry per line in `speakers`); `lines` in `script.json` is a mirror
for people to read, rebuilt from those fields by `dialogue_lines()` and never read back as the source.
"""

from __future__ import annotations

TEMPLATE = "T6"
# The opponent is a made-up role, never a personal name, so no invented name can match a real person. Fixed per
# channel: Byte gets the Hacker, Revo gets the Customer.
OPPONENTS = {"byte": "Hacker", "revo": "Customer"}
# One stock Edge voice per opponent: a different gender from its character, and never en-GB (that is ARVEX's own
# Ryan voice). Backups if an id is retired: en-US-JennyNeural, en-IE-EmilyNeural.
OPPONENT_VOICES = {"Hacker": "en-US-AriaNeural", "Customer": "en-AU-NatashaNeural"}
LINES_MIN = 6
LINES_MAX = 12


def dialogue_lines(data: dict) -> list[tuple[str, str]]:
    """(speaker, text) for each spoken line of a saved script, from hook, point and end_line. A speaker is ""
    when `speakers` is missing or doesn't match the lines."""
    point = data.get("point") if isinstance(data.get("point"), list) else []
    texts = [t for t in (data.get("hook"), *point, data.get("end_line")) if isinstance(t, str) and t.strip()]
    raw = data.get("speakers")
    speakers = [s.strip() if isinstance(s, str) else "" for s in raw] if isinstance(raw, list) else []
    if len(speakers) != len(texts):
        speakers = [""] * len(texts)
    return list(zip(speakers, texts, strict=True))


def mirror(data: dict) -> list[dict[str, str]]:
    """The `lines` value for `script.json`."""
    return [{"speaker": s, "text": t} for s, t in dialogue_lines(data)]


def label(speaker: str) -> str:
    """A caption label: the speaker's name in capitals, letters only, at most 12 characters ("BYTE")."""
    return "".join(c for c in speaker if c.isalpha() or c == " ").strip().upper()[:12]


def preview_speakers(data: dict) -> list[str] | None:
    """The phone preview's label for each line it shows (hook, each point, end_line), like ["BYTE", "HACKER", ...],
    for a T6 dialogue whose speakers match those lines. None for any other Short, or when they don't match."""
    if data.get("template") != TEMPLATE:
        return None
    point = data.get("point") if isinstance(data.get("point"), list) else []
    shown = [data.get("hook"), *(p for p in point if isinstance(p, str)), data.get("end_line")]
    labels = [label(s) for s, _ in dialogue_lines(data)]
    return labels if len(labels) == len(shown) and all(labels) else None
