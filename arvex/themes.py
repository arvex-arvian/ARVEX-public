"""Named screen-look themes (#1239): the one home of the theme palettes.

The ui-designer's four starter palettes from #1239. A theme changes hue only; brightness, motion and timing for
each face state stay as they are. `message()` builds the face page's theme message ({"type": "theme", "palette": ...},
read by web/app-theme.js); `None` as the palette brings back today's look.

web/app-demo.js keeps a copy for the backend-free preview (?demo&theme=blue-green); tests/test_themes.py checks the
copy matches this file, so a palette is changed here and the preview is updated to match.

The voice commands, the saved setting and the `set_theme` tool are the theme skill (`arvex/skills/theme.py`). HQ on
this PC gets the same message on `/levels?only=theme` (`arvex/levels_theme.py`). The light strips don't follow the
theme yet (#1239).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SLOTS = ("primary", "secondary", "listen", "think", "speak", "core", "glow", "background")
HEX = re.compile(r"#[0-9a-f]{6}")  # used with fullmatch: "$" would let a trailing newline through (#2195)


@dataclass(frozen=True)
class Theme:
    key: str  # the preview's ?theme= name
    name: str  # what ARVEX says back
    palette: dict[str, str]  # slot -> "#rrggbb"
    words: tuple[str, ...]  # other ways to say it


def _theme(key: str, name: str, hexes: str, *words: str) -> Theme:
    palette = dict(zip(SLOTS, hexes.split(), strict=True))
    return Theme(key, name, palette, words)


#                  primary secondary listen  think   speak   core    glow    background
THEMES: tuple[Theme, ...] = (
    _theme("blue-green", "Blue and green",
           "#1f8cf0 #22e6a0 #4dffc4 #ffb04a #3cb4ff #2ee89a #7affd9 #04120f", "green and blue", "blue green"),
    _theme("blue-purple", "Blue and purple",
           "#4a74ff #a45cff #c590ff #ffb04a #6c8cff #b35cff #c9a8ff #09071c", "purple and blue", "blue purple"),
    _theme("burgundy-gold", "Burgundy and gold",
           "#d8445f #ffc45a #ff6f8a #ffd27a #ee5a74 #ffb347 #ffd9a0 #14050b", "gold and burgundy", "burgundy gold",
           "maroon and gold"),
    _theme("white-rose", "White and rose",
           "#8a93a6 #ff7aa2 #ffb3c8 #ffb04a #f4f6ff #ff6f96 #ffd6e2 #100709", "rose and white", "white rose",
           "pearl and rose"),
)
_BY_KEY = {theme.key: theme for theme in THEMES}


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z ]+", " ", text.lower().replace("&", " and ").replace("-", " ")).split())


def get(key: str) -> Theme | None:
    """The theme with this preview key ("blue-green"), or None."""
    return _BY_KEY.get(key)


def find(text: str) -> Theme | None:
    """The theme named anywhere in `text` ("ARVEX, blue and green theme"), or None. Longest name wins."""
    said = f" {_plain(text)} "
    best: tuple[int, Theme] | None = None
    for theme in THEMES:
        for name in (theme.name, theme.key, *theme.words):
            spoken = _plain(name)
            if f" {spoken} " in said and (best is None or len(spoken) > best[0]):
                best = (len(spoken), theme)
    return best[1] if best else None


def names() -> list[str]:
    """The themes' spoken names, in order ("list themes")."""
    return [theme.name for theme in THEMES]


def message(theme: Theme | None) -> dict:
    """The face page's theme message; None is "theme off" (today's look)."""
    if theme is None:
        return {"type": "theme", "name": None, "palette": None}
    return {"type": "theme", "name": theme.name, "palette": dict(theme.palette)}


def valid(palette: dict) -> bool:
    """True when `palette` has exactly the 8 slots, each "#rrggbb" (the same check as web/app-theme.js)."""
    return (isinstance(palette, dict) and set(palette) == set(SLOTS)
            and all(isinstance(palette[s], str) and HEX.fullmatch(palette[s]) for s in SLOTS))
