"""The "Top 5" cards (#1104): drawn with Pillow, turned into silent mp4 clips with ffmpeg, like `titlecard.py`.

An item clip is its rank card for a second, then its reveal card held long. The edit step cuts a clip to the length
of its spoken line (and loops one that is shorter, which would bring the rank card back), so the hold is longer
than any line can be. The clip keeps the `line-<n>-title.mp4` name, so the edit step needs no change.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from .ffmpeg import ENCODE, FPS, HEIGHT, WIDTH, Runner, run_ffmpeg
from .ranking import Ranking, RankItem

Colour = tuple[int, int, int]

FONT_FILE = Path("C:/Windows/Fonts/segoeuib.ttf")
BACKGROUND: Colour = (6, 14, 24)
WHITE: Colour = (240, 246, 252)
MUTED: Colour = (170, 185, 200)
MARGIN = 90
ACCENTS: dict[str, Colour] = {"revo": (255, 140, 40), "nova": (120, 220, 255), "byte": (90, 230, 130)}
DEFAULT_ACCENT = ACCENTS["nova"]
TITLE_SECONDS = 3
RANK_SECONDS = 1.0
HOLD_SECONDS = 15.0
CLIP_TIMEOUT = 30.0
_EDGE = ".,!?:;\"'()"


def accent_of(channel: str | None) -> Colour:
    return ACCENTS.get((channel or "").lower(), DEFAULT_ACCENT)


def _font(size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(str(FONT_FILE), size)
    except OSError:
        return ImageFont.load_default(size=size)


def _canvas():
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    return image, ImageDraw.Draw(image)


def _wrap(draw, text: str, font, width: int) -> list[str]:
    rows: list[str] = []
    for word in text.split():
        trial = f"{rows[-1]} {word}" if rows else word
        if rows and draw.textlength(trial, font=font) <= width:
            rows[-1] = trial
        else:
            rows.append(word)
    return rows or [""]


def _centred(draw, y: float, text: str, font, fill: Colour) -> None:
    draw.text(((WIDTH - draw.textlength(text, font=font)) / 2, y), text, font=font, fill=fill)


def draw_title(lines: list[str], keywords: list[str], out: Path, accent: Colour = DEFAULT_ACCENT) -> None:
    """The opening card: the title on one or two lines, the keyword words in the accent colour."""
    image, draw = _canvas()
    wanted = {w.strip(_EDGE).lower() for kw in keywords for w in kw.split()}
    size = 130
    while size > 40 and max(draw.textlength(line, font=_font(size)) for line in lines) > WIDTH - 2 * MARGIN:
        size -= 6
    font = _font(size)
    step = size * 1.35
    y = (HEIGHT - step * len(lines)) / 2
    space = draw.textlength(" ", font=font)
    for line in lines:
        x = (WIDTH - draw.textlength(line, font=font)) / 2
        for word in line.split():
            draw.text((x, y), word, font=font, fill=accent if word.strip(_EDGE).lower() in wanted else WHITE)
            x += draw.textlength(word, font=font) + space
        y += step
    image.save(out, "PNG")


def draw_rank(rank: int, out: Path, accent: Colour = DEFAULT_ACCENT) -> None:
    """The rank card: a huge number in the middle."""
    image, draw = _canvas()
    _centred(draw, HEIGHT * 0.5 - 440, f"#{rank}", _font(640), accent)
    image.save(out, "PNG")


def draw_reveal(item: RankItem, out: Path, accent: Colour = DEFAULT_ACCENT) -> None:
    """The reveal card: a small number, the name and the reason, in the top two thirds so captions stay clear."""
    image, draw = _canvas()
    _centred(draw, 260, f"#{item.rank}", _font(220), accent)
    y = 620.0
    for size, text, fill in ((110, item.name, WHITE), (60, item.reason, MUTED)):
        font = _font(size)
        for row in _wrap(draw, text, font, WIDTH - 2 * MARGIN):
            _centred(draw, y, row, font, fill)
            y += size * 1.3
        y += 50
    image.save(out, "PNG")


class RankCards:
    def __init__(self, runner: Runner = run_ffmpeg) -> None:
        self.runner = runner

    async def title(self, ranking: Ranking, out: Path, channel: str | None = None,
                    seconds: int = TITLE_SECONDS) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        png = out.with_suffix(".png")
        try:
            await asyncio.to_thread(draw_title, ranking.title, ranking.keywords, png, accent_of(channel))
            await self.runner(["-loop", "1", "-framerate", str(FPS), "-i", str(png), "-t", str(seconds),
                               "-vf", "format=yuv420p", *ENCODE, str(out)], CLIP_TIMEOUT)
        finally:
            png.unlink(missing_ok=True)

    async def item(self, item: RankItem, out: Path, channel: str | None = None,
                   rank_seconds: float = RANK_SECONDS, hold: float = HOLD_SECONDS) -> None:
        """The rank card for `rank_seconds`, then the reveal card for `hold`, as one clip."""
        out.parent.mkdir(parents=True, exist_ok=True)
        rank_png, reveal_png = out.with_name(out.stem + ".rank.png"), out.with_name(out.stem + ".reveal.png")
        accent = accent_of(channel)
        try:
            await asyncio.to_thread(draw_rank, item.rank, rank_png, accent)
            await asyncio.to_thread(draw_reveal, item, reveal_png, accent)
            await self.runner(["-loop", "1", "-framerate", str(FPS), "-t", f"{rank_seconds:g}", "-i", str(rank_png),
                               "-loop", "1", "-framerate", str(FPS), "-t", f"{hold:g}", "-i", str(reveal_png),
                               "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[v]",
                               "-map", "[v]", *ENCODE, str(out)], CLIP_TIMEOUT)
        finally:
            rank_png.unlink(missing_ok=True)
            reveal_png.unlink(missing_ok=True)
