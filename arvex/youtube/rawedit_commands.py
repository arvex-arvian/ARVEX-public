"""The ffmpeg arguments and Whisper words of a raw-clips edit (#2083), kept apart from the job in `rawedit.py`.

Arguments are a list, never a shell line, so a clip name with spaces or other scripts is passed as it is.
"""

from __future__ import annotations

import math
from pathlib import Path

from .cut_model import RATE
from .ffmpeg import FIT, HEIGHT, WIDTH
from .rawedit_cuts import Piece
from .voiceover_audio import TIMER_RATE
from .words import Word, script_words

JOIN_FADE = 0.01  # a 10 ms fade at each join, so a cut never clicks
# A light punch-in (about 1.12x, centred) on every other piece of the same clip, so a jump cut reads as a zoom cut
# (#2189). Even sizes, as H.264's 4:2:0 needs.
ZOOM_SIZE = (1210, 2150)
ZOOM = f"scale={ZOOM_SIZE[0]}:{ZOOM_SIZE[1]},crop={WIDTH}:{HEIGHT}"
# The render is only an input to make_short's caption burn, so it is written lossless (fast, quality 0): the burn is
# the one lossy encode (#2189). It is bigger on disk, and it stays so the Short can be made again.
INTERMEDIATE = ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0"]


def heard_words(timed: list[tuple[str, float, float]]) -> list[Word]:
    """Whisper's words as single tokens with sane times; punctuation-only tokens are dropped."""
    out = []
    for text, start, end in timed:
        start, end = float(start), float(end)
        if not (math.isfinite(start) and math.isfinite(end)):
            continue
        for token in str(text).split():
            if script_words(token):
                out.append(Word(token, max(0.0, start), max(start, end)))
    return out


def decode_command(clip: Path, out: Path) -> list[str]:
    """The clip's first sound track as 16 kHz mono WAV, for Whisper. Fails on a clip without sound."""
    return ["-i", str(clip), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(TIMER_RATE), "-c:a", "pcm_s16le",
            str(out)]


def zoomed(pieces: list[Piece]) -> list[bool]:
    """Which pieces get the punch-in: every other piece in a run from the same clip, so each jump cut changes the
    framing; the first piece of each clip is never zoomed."""
    out: list[bool] = []
    for k, p in enumerate(pieces):
        out.append(k > 0 and pieces[k - 1].clip == p.clip and not out[-1])
    return out


def render_graph(pieces: list[Piece]) -> str:
    """The one render's filter graph: each piece (input k) fitted (`FIT`, padded, never stretched), lightly zoomed on
    alternate jump cuts (`ZOOM`) and faded, all joined in order. ffmpeg reads it from a file, so a choppy edit stays
    under Windows' 32k command line."""
    chains: list[str] = []
    for k, (p, zoom) in enumerate(zip(pieces, zoomed(pieces), strict=True)):
        fit = f"{FIT},{ZOOM}" if zoom else FIT
        chains.append(f"[{k}:v:0]setpts=PTS-STARTPTS,{fit},setsar=1[v{k}]")
        chains.append(f"[{k}:a:0]asetpts=PTS-STARTPTS,aformat=sample_rates={RATE}:channel_layouts=mono,"
                      f"afade=t=in:d={JOIN_FADE},afade=t=out:st={max(0.0, p.seconds - JOIN_FADE):.3f}:d={JOIN_FADE}"
                      f"[a{k}]")
    joined = "".join(f"[v{k}][a{k}]" for k in range(len(pieces)))
    return ";".join([*chains, f"{joined}concat=n={len(pieces)}:v=1:a=1[v][a]"])


def render_command(clips: list[Path], pieces: list[Piece], graph: Path, video: Path, voice: Path) -> list[str]:
    """One ffmpeg call: each piece is its own seeked input, run through `graph` (the file holding `render_graph`;
    ffmpeg 7's `-/filter_complex` reads the value from a file), then written as the silent 1080x1920 clip and the
    mono voice track. The video is lossless (`INTERMEDIATE`); make_short does the one lossy encode."""
    args: list[str] = []
    for p in pieces:
        args += ["-ss", f"{p.start:.3f}", "-t", f"{p.seconds:.3f}", "-i", str(clips[p.clip])]
    return [*args, "-/filter_complex", str(graph),
            "-map", "[v]", "-an", *INTERMEDIATE, "-movflags", "+faststart",
            str(video), "-map", "[a]", "-vn", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(voice)]
