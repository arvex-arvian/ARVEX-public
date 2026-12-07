"""A 1080x1920 title card: the text drawn with Pillow, turned into a silent mp4 with ffmpeg."""

from __future__ import annotations

import asyncio
from pathlib import Path

from .ffmpeg import ENCODE, FPS, HEIGHT, WIDTH, Runner, run_ffmpeg

SECONDS = 3
FONT_FILE = Path("C:/Windows/Fonts/segoeui.ttf")
MARGIN = 90
SIZE = 96


def draw_card(text: str, out: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype(str(FONT_FILE), SIZE)
    except OSError:
        font = ImageFont.load_default(size=SIZE)
    image = Image.new("RGB", (WIDTH, HEIGHT), (6, 14, 24))
    draw = ImageDraw.Draw(image)
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if current and draw.textlength(trial, font=font) > WIDTH - 2 * MARGIN:
            lines.append(current)
            current = word
        else:
            current = trial
    lines.append(current)
    step = SIZE * 1.3
    y = (HEIGHT - step * len(lines)) / 2
    for line in lines:
        draw.text(((WIDTH - draw.textlength(line, font=font)) / 2, y), line, font=font, fill=(120, 220, 255))
        y += step
    image.save(out, "PNG")


class TitleCards:
    def __init__(self, runner: Runner = run_ffmpeg) -> None:
        self.runner = runner

    async def make(self, text: str, out: Path, seconds: int = SECONDS) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        png = out.with_suffix(".png")
        try:
            await asyncio.to_thread(draw_card, text, png)
            await self.runner(["-loop", "1", "-framerate", str(FPS), "-i", str(png), "-t", str(seconds),
                               "-vf", "format=yuv420p", *ENCODE, str(out)], 30.0)
        finally:
            png.unlink(missing_ok=True)
