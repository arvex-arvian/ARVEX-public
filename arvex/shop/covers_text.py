"""The listing images' text: the font and fitting a title by measuring it, moved out of `covers.py` (#1744).

Text is fitted by measuring with the font that really loaded, so the title is never cut off the edge.
"""

from __future__ import annotations

from pathlib import Path

from PIL import ImageDraw, ImageFont

FONT_FILE = Path("C:/Windows/Fonts/segoeui.ttf")
STEP = 4

Font = ImageFont.FreeTypeFont


def load_font(size: int) -> Font:
    try:
        return ImageFont.truetype(str(FONT_FILE), size)
    except OSError:
        return ImageFont.load_default(size=size)


def _width(draw: ImageDraw.ImageDraw, text: str, font: Font) -> float:
    return draw.textlength(text, font=font)


def _ellipsize(draw: ImageDraw.ImageDraw, text: str, font: Font, width: int) -> str:
    """`text` cut with "..." so that it is at most `width` pixels wide."""
    if _width(draw, text, font) <= width:
        return text
    text = text.rstrip()
    while text and _width(draw, text + "...", font) > width:
        text = text[:-1].rstrip()
    return text + "..." if text else ""


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: Font, width: int) -> list[str]:
    """Greedy word wrap; a word wider than `width` is broken by letters."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if _width(draw, trial, font) <= width:
            current = trial
            continue
        if current:
            lines.append(current)
            current = ""
        while _width(draw, word, font) > width and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and _width(draw, word[:cut], font) > width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        lines.append(current)
    return lines or [""]


def fit_title(draw: ImageDraw.ImageDraw, text: str, box: tuple[int, int], max_size: int,
              min_size: int) -> tuple[Font, list[str]]:
    """The biggest font (stepping down by 4 px) whose wrapped lines fit `box` = (width, max lines).

    At the smallest size, lines past the limit are dropped and the last one ends in "...".
    """
    width, max_lines = box
    size = max_size
    while True:
        font = load_font(size)
        lines = _wrap(draw, text, font, width)
        if len(lines) <= max_lines:
            return font, lines
        if size - STEP < min_size:
            break
        size = max(size - STEP, min_size)
    kept = lines[:max_lines]
    kept[-1] = _ellipsize(draw, " ".join(lines[max_lines - 1:]), font, width)
    return font, kept
