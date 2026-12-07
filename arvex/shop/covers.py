"""The three listing images (#864), drawn with Pillow: dark, holographic, cyan, readable at thumbnail size.

Same product, same art: the particles are seeded from the product id. Pure and sync (run it in a thread);
it writes only into the folder it is given. Text is fitted by measuring with the font that really loaded,
so the title is never cut off the edge of the image.

The font and title fitting live in `covers_text` (#1744) and are imported back, so
`from arvex.shop.covers import X` works.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: F401

from .covers_text import FONT_FILE, STEP, Font, _ellipsize, _width, _wrap, fit_title, load_font  # noqa: F401
from .listing import Facts, Listing

SIZES = {"cover.png": (1280, 720), "thumbnail.png": (600, 600), "preview.png": (1280, 720)}
STYLE = {
    "bg_top": (2, 6, 12), "bg_bottom": (6, 24, 42), "ink": (230, 251, 255), "accent": (70, 200, 255),
    "ink_dim": (160, 220, 245), "glow_alpha": 90, "glow_blur": 40,
    "particles": 260, "particle_r": (1, 3), "particle_alpha": (40, 150),
    "frame_inset": 28, "frame_width": 2, "label_size": 30, "label_tracking": 6,
}
TITLE_FIT = {  # (max_size, min_size, max_lines, margin)
    "cover.png": (112, 56, 2, 96),
    "thumbnail.png": (96, 48, 3, 56),
    "preview.png": (64, 40, 1, 96),
}
KEEP_OFF = 40  # particles stay this far from the text
MAX_CARDS = 8


def _gradient(size: tuple[int, int]) -> Image.Image:
    w, h = size
    top, bottom = STYLE["bg_top"], STYLE["bg_bottom"]
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for y in range(h):
        t = y / max(h - 1, 1)
        r, g, b = (round(a + (z - a) * t) for a, z in zip(top, bottom, strict=True))
        draw.line([(0, y), (w, y)], fill=(r, g, b))
    return image


def _background(name: str, seed: str, avoid: tuple[int, int, int, int] | None) -> Image.Image:
    """Gradient, frame, a soft glow and a halo of particles; none of them closer than KEEP_OFF to `avoid`."""
    size = SIZES[name]
    w, h = size
    rng = random.Random(f"{seed}/{name}")
    image = _gradient(size).convert("RGBA")
    glow = Image.new("RGBA", size, (*STYLE["accent"], 0))  # accent everywhere, so the blur doesn't darken the edge
    gd = ImageDraw.Draw(glow)
    cx, cy = w / 2, h / 2
    gd.ellipse([cx - w * 0.35, cy - h * 0.3, cx + w * 0.35, cy + h * 0.3], fill=(*STYLE["accent"], STYLE["glow_alpha"]))
    image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(STYLE["glow_blur"])))
    dots = Image.new("RGBA", size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(dots)
    near = (avoid[0] - KEEP_OFF, avoid[1] - KEEP_OFF, avoid[2] + KEEP_OFF, avoid[3] + KEEP_OFF) if avoid else None
    for i in range(STYLE["particles"]):
        if i % 3:  # two thirds on a wide arc around the middle, the rest scattered
            a = rng.uniform(0, math.tau)
            k = rng.uniform(0.85, 1.15)
            x, y = cx + math.cos(a) * w * 0.4 * k, cy + math.sin(a) * h * 0.42 * k
        else:
            x, y = rng.uniform(0, w), rng.uniform(0, h)
        r = rng.uniform(*STYLE["particle_r"])
        alpha = rng.randint(*STYLE["particle_alpha"])
        if near and near[0] <= x <= near[2] and near[1] <= y <= near[3]:
            continue
        dd.ellipse([x - r, y - r, x + r, y + r], fill=(*STYLE["accent"], alpha))
    inset = STYLE["frame_inset"]
    dd.rectangle([inset, inset, w - inset, h - inset], outline=(*STYLE["accent"], 120), width=STYLE["frame_width"])
    image.alpha_composite(dots)
    return image


def _label(draw: ImageDraw.ImageDraw, text: str, xy: tuple[int, int]) -> None:
    font = load_font(STYLE["label_size"])
    x, y = xy
    for ch in text.upper():
        draw.text((x, y), ch, font=font, fill=STYLE["accent"])
        x += _width(draw, ch, font) + STYLE["label_tracking"]


def _title_layout(name: str, title: str, centre_y: float, scratch: ImageDraw.ImageDraw
                  ) -> tuple[Font, list[str], tuple[int, int, int, int]]:
    """The fitted title and the box (left, top, right, bottom) it covers, centred on `centre_y`."""
    w, _ = SIZES[name]
    big, small, max_lines, margin = TITLE_FIT[name]
    font, lines = fit_title(scratch, title, (w - 2 * margin, max_lines), big, small)
    line_h = round(font.size * 1.2)
    top = round(centre_y - line_h * len(lines) / 2)
    widest = max(_width(scratch, line, font) for line in lines)
    return font, lines, (round((w - widest) / 2), top, round((w + widest) / 2), top + line_h * len(lines))


def _draw_lines(draw: ImageDraw.ImageDraw, font: Font, lines: list[str], width: int, top: int) -> None:
    line_h = round(font.size * 1.2)
    for n, line in enumerate(lines):
        draw.text((width / 2, top + n * line_h), line, font=font, fill=STYLE["ink"], anchor="ma")


def _scratch() -> ImageDraw.ImageDraw:
    return ImageDraw.Draw(Image.new("RGB", (1, 1)))


def _cover(listing: Listing, facts: Facts, name: str) -> Image.Image:
    w, h = SIZES[name]
    thumb = name == "thumbnail.png"
    font, lines, box = _title_layout(name, listing.title, h * (0.5 if thumb else 0.46), _scratch())
    sub = None if thumb else facts.one_line
    sub_font = load_font(40)
    if sub:
        sub = _ellipsize(_scratch(), sub, sub_font, w - 2 * TITLE_FIT[name][3])
        box = (min(box[0], round((w - _width(_scratch(), sub, sub_font)) / 2)), box[1],
               max(box[2], round((w + _width(_scratch(), sub, sub_font)) / 2)), box[3] + 24 + 48)
    image = _background(name, facts.id, box)
    draw = ImageDraw.Draw(image)
    _label(draw, facts.kind, (STYLE["frame_inset"] + 40, STYLE["frame_inset"] + 28))
    _draw_lines(draw, font, lines, w, box[1])
    if sub:
        draw.text((w / 2, box[1] + round(font.size * 1.2) * len(lines) + 24), sub, font=sub_font,
                  fill=STYLE["ink_dim"], anchor="ma")
    return image


def _preview(listing: Listing, facts: Facts, name: str) -> Image.Image:
    w, h = SIZES[name]
    image = _background(name, facts.id, None)
    margin = TITLE_FIT[name][3]
    names = list(facts.features) or [facts.title]
    if len(names) > MAX_CARDS:
        names = names[:MAX_CARDS - 1] + [f"+ {len(names) - MAX_CARDS + 1} more"]
    gap, card_h, top = 24, 96, 190
    card_w = (w - 2 * margin - gap) // 2
    boxes = [(margin + (n % 2) * (card_w + gap), top + (n // 2) * (card_h + gap)) for n in range(len(names))]
    cards = Image.new("RGBA", (w, h), (0, 0, 0, 0))  # drawn apart and blended in, so the alpha really blends
    cd = ImageDraw.Draw(cards)
    for x, y in boxes:
        cd.rounded_rectangle([x, y, x + card_w, y + card_h], radius=14, fill=(*STYLE["bg_top"], 200),
                             outline=(*STYLE["accent"], 160), width=2)
    image.alpha_composite(cards)
    draw = ImageDraw.Draw(image)
    head_font, head_lines = fit_title(draw, "What's inside", (w - 2 * margin, 1), *TITLE_FIT[name][:2])
    _draw_lines(draw, head_font, head_lines, w, 70)
    for (x, y), text in zip(boxes, names, strict=True):
        for size in (36, 32, 28):
            font = load_font(size)
            if _width(draw, text, font) <= card_w - 48:
                break
        text = _ellipsize(draw, text, font, card_w - 48)
        draw.text((x + 24, y + card_h / 2), text, font=font, fill=STYLE["ink"], anchor="lm")
    return image


def make_covers(listing: Listing, facts: Facts, folder: Path) -> list[Path]:
    """Write cover.png, thumbnail.png and preview.png into `folder` (which must exist). Returns the paths."""
    out: list[Path] = []
    for name in SIZES:
        image = _preview(listing, facts, name) if name == "preview.png" else _cover(listing, facts, name)
        path = Path(folder) / name
        image.convert("RGB").save(path, "PNG")
        out.append(path)
    return out
