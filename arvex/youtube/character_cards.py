"""The AI character's poses and line cards (#933), moved out of `character.py` (#1766).

The poses are Dilshan's own PNGs on the PC, one `<pose>.png` per pose name ("thumbs up" is `thumbs-up.png`).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from .character_profile import CLIP_SECONDS, CLIP_TIMEOUT
from .ffmpeg import ENCODE, FPS, HEIGHT, WIDTH, Runner
from .titlecard import FONT_FILE


def pose_file(pose: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", pose.lower()).strip("-") + ".png"


def pose_files(folder: Path, poses: Sequence[str]) -> dict[str, Path] | None:
    """Each pose's PNG in `folder`, or None when the folder or any of these poses' files is missing."""
    found: dict[str, Path] = {}
    for pose in poses:
        path = folder / pose_file(pose)
        if not path.is_file():
            return None
        found[pose] = path
    return found


NAVY, CYAN, WHITE, DIM = (8, 16, 38), (80, 220, 255), (240, 248, 255), (40, 70, 110)
MARGIN = 80
POSE_SIZE = 420  # bottom-right, below the burnt-in captions
HEADLINE_SIZE, COUNTER_SIZE, SMALL_SIZE = 96, 56, 44


def _font(size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(str(FONT_FILE), size)
    except OSError:
        return ImageFont.load_default(size=size)


def _wrapped(draw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if current and draw.textlength(trial, font=font) > width:
            lines.append(current)
            current = word
        else:
            current = trial
    return [*lines, current] if current else lines


def draw_line_card(out: Path, headline: str, pose_png: Path, counter: str, chapter: int, chapters: int,
                   label: str) -> None:
    """One 1080x1920 frame: navy background, chapter bar on top, the label and headline top-left, the counter
    bottom-left and the pose bottom-right. Raises OSError if the pose can't be read."""
    from PIL import Image, ImageDraw, UnidentifiedImageError

    image = Image.new("RGB", (WIDTH, HEIGHT), NAVY)
    draw = ImageDraw.Draw(image)
    bar = (WIDTH - 2 * MARGIN) / max(chapters, 1)
    for i in range(chapters):
        x = MARGIN + i * bar
        draw.rectangle((x + 4, 110, x + bar - 4, 126), fill=CYAN if i < chapter else DIM)
    draw.text((MARGIN, 170), label.upper(), font=_font(SMALL_SIZE), fill=CYAN)
    font = _font(HEADLINE_SIZE)
    y = 250
    for line in _wrapped(draw, headline.upper(), font, WIDTH - 2 * MARGIN)[:4]:
        draw.text((MARGIN, y), line, font=font, fill=WHITE)
        y += int(HEADLINE_SIZE * 1.25)
    draw.text((MARGIN, HEIGHT - 300), counter, font=_font(COUNTER_SIZE), fill=CYAN)
    try:
        with Image.open(pose_png) as raw:
            pose = raw.convert("RGBA")
    except UnidentifiedImageError as exc:
        raise OSError("the pose isn't a picture") from exc
    pose.thumbnail((POSE_SIZE, POSE_SIZE))
    image.paste(pose, (WIDTH - MARGIN - pose.width, HEIGHT - MARGIN - pose.height), pose)
    image.save(out, "PNG")


async def make_line_clip(runner: Runner, png: Path, out: Path) -> None:
    """The card as a silent mp4, the way `titlecard.py` makes one. The png is removed afterwards."""
    try:
        await runner(["-loop", "1", "-framerate", str(FPS), "-i", str(png), "-t", str(CLIP_SECONDS),
                      "-vf", "format=yuv420p", *ENCODE, str(out)], CLIP_TIMEOUT)
    finally:
        png.unlink(missing_ok=True)
