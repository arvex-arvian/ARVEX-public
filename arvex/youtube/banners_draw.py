"""Drawing the channel banner options (#1061): the size and safe-area rules, the layouts and the JPEG bytes. Split
out of `banners.py` (#1767), where the privacy rules are described. `from arvex.youtube.banners import X` still
works for every name here."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

from .channels import Channel

if TYPE_CHECKING:  # Pillow is imported where it is used, so the server and the skill start without it
    from PIL import Image, ImageDraw

    from ..shop.covers import Font

SIZE = (2560, 1440)
SAFE = (507, 508, 2053, 931)  # left, top, right, bottom: 1546x423, centred
MAX_BYTES = 6_000_000  # YouTube's limit is 6 MB; a banner must be under it
OPTIONS = ("A", "B", "C")
MAX_PHOTOS = 3  # B shows up to three side by side
QUALITIES = (90, 85, 80, 70, 60, 50)
GAP = 24  # between photos, and between the photos and the name
NAME_H = 110  # the name's band under the photos in A and B
NAME_SIZES = (150, 24)  # biggest and smallest font for the name
COLOURS = {"nova": (36, 92, 220), "byte": (20, 150, 120), "revo": (200, 70, 30)}  # each channel's panel colour
INK = (255, 255, 255)

Rect = tuple[int, int, int, int]  # left, top, right, bottom


class BannerError(Exception):
    """Nothing was changed, or YouTube didn't confirm it. The message is short and safe to say aloud."""


@dataclass(frozen=True)
class Layout:
    photos: list[Rect]  # one per photo used, in order
    name: Rect  # where the channel name is drawn
    panel: Rect | None = None  # C: the channel-colour panel behind the name


def _fit(size: tuple[int, int], box: Rect) -> Rect:
    """The biggest rect of `size`'s shape that fits inside `box`, centred in it."""
    w, h = max(size[0], 1), max(size[1], 1)
    bw, bh = box[2] - box[0], box[3] - box[1]
    scale = min(bw / w, bh / h)
    fw, fh = max(1, int(w * scale)), max(1, int(h * scale))
    left, top = box[0] + (bw - fw) // 2, box[1] + (bh - fh) // 2
    return left, top, left + fw, top + fh


def layout(letter: str, sizes: list[tuple[int, int]]) -> Layout:
    """Where each photo and the name go. Pure. Every rect sits inside SAFE.
    A: the first photo centred, name below. B: up to three photos side by side, name below.
    C: the first photo on the left, the name on the right on the channel colour."""
    if letter not in OPTIONS or not sizes:
        raise ValueError("a letter A-C and at least one photo")
    left, top, right, bottom = SAFE
    photos_box = (left, top, right, bottom - NAME_H - GAP)
    name_box = (left, bottom - NAME_H, right, bottom)
    if letter == "A":
        return Layout([_fit(sizes[0], photos_box)], name_box)
    if letter == "B":
        used = sizes[:MAX_PHOTOS]
        cell = (right - left - GAP * (len(used) - 1)) // len(used)
        rects = [_fit(s, (left + i * (cell + GAP), top, left + i * (cell + GAP) + cell, photos_box[3]))
                 for i, s in enumerate(used)]
        return Layout(rects, name_box)
    middle = (left + right) // 2
    photo = _fit(sizes[0], (left, top, middle - GAP // 2, bottom))
    panel = (photo[2] + GAP, top, right, bottom)
    pad = 32
    return Layout([photo], (panel[0] + pad, top + pad, right - pad, bottom - pad), panel)


def inside(rect: Rect, box: Rect = SAFE) -> bool:
    return box[0] <= rect[0] <= rect[2] <= box[2] and box[1] <= rect[1] <= rect[3] <= box[3]


def _name_font(draw: ImageDraw.ImageDraw, text: str, box: Rect) -> Font:
    """The biggest font whose `text` fits inside `box`, measured with the font that really loaded."""
    from ..shop.covers import load_font

    big, small = NAME_SIZES
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    for size in range(big, small - 1, -4):
        font = load_font(size)
        if inside(_rounded(draw.textbbox((cx, cy), text, font=font, anchor="mm")), box):
            return font
    return load_font(small)


def _rounded(bbox: tuple[float, float, float, float]) -> Rect:
    return int(bbox[0]), int(bbox[1]), int(bbox[2] + 0.999), int(bbox[3] + 0.999)


def name_bbox(text: str, box: Rect) -> Rect:
    """Where `text` lands when drawn in `box`. For the safe-area check and the tests."""
    from PIL import Image, ImageDraw

    draw =ImageDraw.Draw(Image.new("RGB", (1, 1)))
    font = _name_font(draw, text, box)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return _rounded(draw.textbbox((cx, cy), text, font=font, anchor="mm"))


def _open_photo(path: Path) -> Image.Image | None:
    """The photo upright, as plain RGB pixels (its EXIF is left behind); None when it can't be read."""
    from PIL import Image, ImageOps

    try:
        with Image.open(path) as img:
            img.draft("RGB", SIZE)  # JPEGs decode at about banner size: fast, and less memory
            upright = ImageOps.exif_transpose(img)
            return upright.convert("RGB")
    except (OSError, Image.DecompressionBombError, ValueError):  # UnidentifiedImageError is an OSError
        return None


def _background(photo: Image.Image) -> Image.Image:
    """The photo filling the whole banner, blurred and darkened: what shows outside the safe area."""
    from PIL import Image, ImageFilter, ImageOps

    small = (SIZE[0] // 4, SIZE[1] // 4)  # blurred small, then scaled up: the same look, much faster
    fill = ImageOps.fit(photo, small).filter(ImageFilter.GaussianBlur(10)).resize(SIZE, Image.Resampling.BILINEAR)
    return Image.blend(fill, Image.new("RGB", SIZE, (0, 0, 0)), 0.55)


def draw_banner(channel: Channel, letter: str, photos: list[Image.Image]) -> Image.Image:
    """One option as a new image made from pixels only, so nothing of the photos' metadata comes along."""
    from PIL import Image, ImageDraw

    plan = layout(letter, [p.size for p in photos])
    banner = _background(photos[0])
    draw = ImageDraw.Draw(banner)
    if plan.panel is not None:
        draw.rectangle(plan.panel, fill=COLOURS.get(channel.id, (40, 40, 40)))
    for photo, rect in zip(photos, plan.photos, strict=False):
        banner.paste(photo.resize((rect[2] - rect[0], rect[3] - rect[1]), Image.Resampling.LANCZOS), rect[:2])
    font = _name_font(draw, channel.name, plan.name)
    cx, cy = (plan.name[0] + plan.name[2]) / 2, (plan.name[1] + plan.name[3]) / 2
    draw.text((cx, cy), channel.name, font=font, fill=INK, anchor="mm")
    return banner


def _jpeg(image: Image.Image) -> bytes:
    """JPEG bytes under MAX_BYTES, stepping the quality down until they fit."""
    for quality in QUALITIES:
        out = BytesIO()
        image.save(out, "JPEG", quality=quality, optimize=True)
        if out.tell() < MAX_BYTES:
            return out.getvalue()
    raise BannerError("a banner came out too big")


def check(path: Path) -> None:
    """Raise BannerError unless `path` is a banner YouTube takes and that carries nothing private: 2560x1440,
    under 6 MB, JPEG or PNG, no EXIF."""
    try:
        from PIL import Image
    except ImportError:
        raise BannerError("the image library Pillow isn't installed") from None
    try:
        if not 0 < path.stat().st_size < MAX_BYTES:
            raise BannerError("the banner file is empty or over 6 megabytes")
        with Image.open(path) as img:
            if img.format not in ("JPEG", "PNG"):
                raise BannerError("the banner isn't a JPEG or PNG")
            if img.size != SIZE:
                raise BannerError("the banner isn't 2560 by 1440")
            if len(img.getexif()) or "exif" in img.info:
                raise BannerError("the banner still has photo details in it")
    except (OSError, Image.DecompressionBombError):
        raise BannerError("the banner file can't be read") from None
