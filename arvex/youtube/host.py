"""Nova, the corner host of a long video (#1114): a picture that pulses while she speaks.

The voice's loudness (an RMS value for each of the 30 video frames) is smoothed (attack of one frame, release of
about 150 ms), then cut into 4 levels with a half-level hysteresis band so it can't flicker between two levels. Each
level is one transparent PNG (scale 1.00 to 1.06, plus a glow ring of growing strength) anchored at its bottom-right
corner, so the growth stays inside the host zone. A run-length ffmpeg concat list of those PNGs is the overlay: no
per-frame filter expressions. Without a picture of Nova on the PC, a badge in her channel colour is drawn instead.
Local only: numpy and Pillow, no network.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

FPS = 30
HOST_WIDTH = 346  # about 18% of 1920
MARGIN = 48  # from the right and bottom edges of the video
GLOW_PAD = 20  # room for the glow ring around the picture inside each PNG
LEVELS = 4
SCALES = (1.00, 1.02, 1.04, 1.06)
GLOW_ALPHA = (0.0, 0.25, 0.45, 0.65)
GLOW_BLUR = 12
RELEASE_FRAMES = 5  # about 150 ms at 30 fps
HYSTERESIS = 0.25  # a level changes only past its edge by this much: a half-level band
NOVA_COLOUR = (36, 92, 220)  # banners.COLOURS["nova"], the channel colour
BADGE = 280
HOST_DIR = "host"
HOST_LIST = "host.txt"
_FONTS = ("bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf")


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    """Mono float32 samples of a 16-bit WAV and its rate. ValueError for anything else."""
    try:
        with wave.open(str(path), "rb") as wav:
            if wav.getsampwidth() != 2:
                raise ValueError("not 16-bit")
            rate, channels = wav.getframerate(), wav.getnchannels()
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    except (wave.Error, EOFError) as exc:
        raise ValueError(str(exc)) from None
    if channels > 1:
        pcm = pcm[: pcm.size // channels * channels].reshape(-1, channels).mean(axis=1)
    return pcm.astype(np.float32) / 32768.0, rate


def envelope(samples: np.ndarray, rate: int, seconds: float) -> np.ndarray:
    """RMS loudness of each video frame of `seconds`, scaled so the loud parts reach 1.0."""
    frames = max(1, round(seconds * FPS))
    edges = np.linspace(0, samples.size, frames + 1).astype(int)
    rms = np.array([float(np.sqrt(np.mean(np.square(samples[a:b])))) if b > a else 0.0
                    for a, b in zip(edges[:-1], edges[1:], strict=True)])
    loud = float(np.percentile(rms[rms > 1e-4], 95)) if np.any(rms > 1e-4) else 0.0
    return np.clip(rms / loud, 0.0, 1.0) if loud > 0 else np.zeros(frames)


def levels_of(env: np.ndarray) -> list[int]:
    """The 0..3 level of every frame: fast attack, slow release, then a hysteresis band at each level edge."""
    out: list[int] = []
    smooth, level = 0.0, 0
    top = LEVELS - 1
    for raw in env:
        smooth = float(raw) if raw > smooth else smooth + (float(raw) - smooth) / RELEASE_FRAMES
        p = smooth * top
        while level < top and p >= level + 0.5 + HYSTERESIS:
            level += 1
        while level > 0 and p <= level - 0.5 - HYSTERESIS:
            level -= 1
        out.append(level)
    return out


def runs(levels: list[int]) -> list[tuple[int, int]]:
    """[(level, frames)] with equal neighbours merged."""
    out: list[tuple[int, int]] = []
    for level in levels:
        if out and out[-1][0] == level:
            out[-1] = (level, out[-1][1] + 1)
        else:
            out.append((level, 1))
    return out


def _font(size: int):
    from PIL import ImageFont

    for name in _FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _picture(image: Path | None):
    """Nova's picture at HOST_WIDTH, or the badge. Returns an RGBA Pillow image."""
    from PIL import Image, ImageDraw, UnidentifiedImageError

    if image is not None:
        try:
            with Image.open(image) as opened:
                picture = opened.convert("RGBA")
            ratio = HOST_WIDTH / picture.width
            return picture.resize((HOST_WIDTH, max(1, min(HOST_WIDTH * 2, round(picture.height * ratio)))),
                                  Image.Resampling.LANCZOS)
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ValueError):
            pass  # a missing or broken picture: the badge below
    badge = Image.new("RGBA", (BADGE, BADGE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(badge)
    draw.ellipse((0, 0, BADGE - 1, BADGE - 1), fill=(*NOVA_COLOUR, 255))
    font = _font(160)
    box = draw.textbbox((0, 0), "N", font=font)
    draw.text(((BADGE - (box[2] - box[0])) / 2 - box[0], (BADGE - (box[3] - box[1])) / 2 - box[1]), "N",
              font=font, fill=(255, 255, 255, 255))
    return badge


def canvas_size(picture) -> tuple[int, int]:
    """The size of every level's PNG: room for the biggest scale and the glow."""
    return (round(picture.width * SCALES[-1]) + 2 * GLOW_PAD, round(picture.height * SCALES[-1]) + 2 * GLOW_PAD)


def draw_levels(image: Path | None, out_dir: Path) -> list[Path]:
    """The 4 level PNGs `level-0.png` .. `level-3.png` in `out_dir`, all the same size."""
    from PIL import Image, ImageDraw, ImageFilter

    picture = _picture(image)
    width, height = canvas_size(picture)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for level in range(LEVELS):
        scaled = picture.resize((round(picture.width * SCALES[level]), round(picture.height * SCALES[level])),
                                Image.Resampling.LANCZOS)
        left, top = width - GLOW_PAD - scaled.width, height - GLOW_PAD - scaled.height  # anchored bottom-right
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        if GLOW_ALPHA[level] > 0:
            ring = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            ImageDraw.Draw(ring).rounded_rectangle(
                (left - 6, top - 6, left + scaled.width + 6, top + scaled.height + 6),
                radius=min(scaled.width, scaled.height) // 2, outline=(*NOVA_COLOUR, round(255 * GLOW_ALPHA[level])),
                width=10)
            canvas.alpha_composite(ring.filter(ImageFilter.GaussianBlur(GLOW_BLUR)))
        canvas.alpha_composite(scaled, (left, top))
        path = out_dir / f"level-{level}.png"
        canvas.save(path)
        paths.append(path)
    return paths


def write_overlay(voice: Path, image: Path | None, folder: Path, seconds: float) -> Path:
    """Draw the levels and write `host/host.txt`, the ffmpeg concat list that is the overlay. Returns its path.
    OSError / ValueError when the voice can't be read."""
    samples, rate = read_wav(voice)
    steps = runs(levels_of(envelope(samples, rate, seconds)))
    out_dir = folder / HOST_DIR
    draw_levels(image, out_dir)
    lines = []
    for level, frames in steps:
        lines += [f"file 'level-{level}.png'", f"duration {frames / FPS:.5f}"]
    lines.append(f"file 'level-{steps[-1][0]}.png'")  # the concat demuxer ignores the last duration
    listing = out_dir / HOST_LIST
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return listing


def overlay_position() -> tuple[str, str]:
    """The ffmpeg `overlay` x and y that put the picture's bottom-right MARGIN from the video's corner."""
    return f"W-w-{MARGIN - GLOW_PAD}", f"H-h-{MARGIN - GLOW_PAD}"
