"""T5 stickman scenes (#1105): one scene per spoken line, drawn locally with Pillow, then a silent 2 s mp4 each.

A scene is a 1-3 word card above a stick figure; Nova (cyan, headset) and Byte (amber, round visor) are told apart
by colour and a prop, and no channel gets a white figure. No browser, no network and no Claude call: the cards come
from the `shots` already in `script.json`, and the timing from `words.json` is applied later by the edit step.

All the clips are made in `visuals/.raw/` and moved into place only when every one is done, so a failure (or no
ffmpeg) leaves no half-written scenes in the draft folder.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..voices import ffmpeg_path
from .edit import spoken_lines
from .ffmpeg import ENCODE, FPS, HEIGHT, WIDTH, FfmpegError, Runner, run_ffmpeg
from .plan import ShortFolder
from .titlecard import FONT_FILE

KIND = "stickman"
SECONDS = 2
CLIP_TIMEOUT = 30.0
CARD_WORDS = 3
FALLBACK_WORDS = 2
SAID_NO_FFMPEG = "I need ffmpeg for the stickman scenes; nothing was made."
SAID_FAILED = "The stickman scenes didn't work, so nothing was made. The reason is in the log."
BACKGROUND = (6, 14, 24)
INK = (245, 245, 245)
FIGURES = {"nova": (0, 200, 255), "byte": (255, 176, 0), None: (170, 140, 255)}  # never white
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’-]*")


class NoFfmpeg(FfmpegError):
    """ffmpeg isn't on this PC; raised before anything is drawn or written."""


@dataclass(frozen=True)
class Scene:
    n: int  # the spoken line, from 1
    words: str  # the card text, 1-3 words
    host: str | None  # "nova" | "byte" | None


def _words(text: object) -> list[str]:
    return _WORD.findall(text) if isinstance(text, str) else []


def card_for(line: str, card: object) -> str:
    """The shot's own words when it is 1-3 words, else the line's two longest words in their spoken order."""
    given = _words(card)
    if 1 <= len(given) <= CARD_WORDS:
        return " ".join(given)
    spoken = _words(line)
    keep = sorted(sorted(range(len(spoken)), key=lambda i: -len(spoken[i]))[:FALLBACK_WORDS])
    return " ".join(spoken[i] for i in keep)


def scenes(lines: list[str], cards: list[str], channel: str | None) -> list[Scene]:
    """One scene per spoken line. `cards[i]` belongs to `lines[i]`; a missing or long one falls back."""
    host = channel if channel in ("nova", "byte") else None
    return [Scene(i, card_for(line, cards[i - 1] if i <= len(cards) else ""), host)
            for i, line in enumerate(lines, 1)]


def _font(size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(str(FONT_FILE), size)
    except OSError:
        return ImageFont.load_default(size=size)


def draw_scene(scene: Scene, out: Path) -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    draw = ImageDraw.Draw(image)
    size = 150
    font = _font(size)
    while size > 60 and draw.textlength(scene.words, font=font) > WIDTH - 160:
        size -= 10
        font = _font(size)
    draw.text(((WIDTH - draw.textlength(scene.words, font=font)) / 2, 330), scene.words, font=font, fill=INK)
    colour, w, cx = FIGURES[scene.host], 18, WIDTH // 2
    draw.ellipse((cx - 75, 645, cx + 75, 795), outline=colour, width=w)  # head
    draw.line((cx, 795, cx, 985), fill=colour, width=w)  # body
    draw.line((cx, 985, cx - 110, 1190), fill=colour, width=w)  # legs
    draw.line((cx, 985, cx + 110, 1190), fill=colour, width=w)
    draw.line((cx, 840, cx - 120, 960), fill=colour, width=w)  # arm down
    draw.line((cx, 840, cx + 130, 740), fill=colour, width=w)  # arm up, the one fixed pose
    draw.line((cx + 130, 740, cx + 170, 650), fill=colour, width=w)
    if scene.host == "nova":  # headset: a band over the head and a mic dot by the mouth
        draw.arc((cx - 95, 625, cx + 95, 815), 180, 360, fill=INK, width=8)
        draw.ellipse((cx + 55, 750, cx + 75, 770), fill=INK)
    elif scene.host == "byte":  # owl-eye visor: two round lenses
        draw.ellipse((cx - 50, 700, cx - 10, 740), outline=INK, width=7)
        draw.ellipse((cx + 10, 700, cx + 50, 740), outline=INK, width=7)
    image.save(out, "PNG")


def _script(folder: ShortFolder) -> dict:
    try:
        data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def plan(folder: ShortFolder) -> list[Scene]:
    """The scenes for the Short in `folder`, read from its `script.json`."""
    data = _script(folder)
    shots = data.get("shots")
    cards = [s if isinstance(s, str) else "" for s in shots] if isinstance(shots, list) else []
    channel = data.get("channel")
    return scenes(spoken_lines(folder), cards, channel if isinstance(channel, str) else None)


class StickmanScenes:
    def __init__(self, runner: Runner = run_ffmpeg, ffmpeg: Callable[[], str | None] = ffmpeg_path) -> None:
        self.runner = runner
        self.ffmpeg = ffmpeg

    async def make(self, folder: ShortFolder) -> list[int]:
        """Write `visuals/line-<n>-stickman.mp4` for every spoken line; returns the line numbers made.
        Raises NoFfmpeg before drawing anything, FfmpegError or OSError with nothing moved into place."""
        if self.ffmpeg() is None:
            raise NoFfmpeg("ffmpeg isn't installed (pip install imageio-ffmpeg)")
        todo = await asyncio.to_thread(plan, folder)
        if not todo:
            return []
        raw = folder.raw
        made: list[tuple[Path, Path]] = []
        try:
            raw.mkdir(parents=True, exist_ok=True)
            for scene in todo:
                png = raw / f"line-{scene.n}-{KIND}.png"
                clip = raw / f"line-{scene.n}-{KIND}.mp4"
                made.append((png, clip))
                await asyncio.to_thread(draw_scene, scene, png)
                await self.runner(["-loop", "1", "-framerate", str(FPS), "-i", str(png), "-t", str(SECONDS),
                                   "-vf", "format=yuv420p", *ENCODE, str(clip)], CLIP_TIMEOUT)
                if not clip.is_file() or clip.stat().st_size == 0:
                    raise FfmpegError("ffmpeg made no clip")
            for scene, (_png, clip) in zip(todo, made, strict=True):
                os.replace(clip, folder.clip(scene.n, KIND))
        finally:
            for png, clip in made:
                png.unlink(missing_ok=True)
                clip.unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                raw.rmdir()  # only if nothing else (a screen recording) is in there
        return [s.n for s in todo]
