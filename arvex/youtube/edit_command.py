"""The edit step's caption files, T7 overlays and ffmpeg commands, moved out of `edit.py` (#1766).

Captions are written as `captions.ass` (burned in) and `captions.srt` (for the upload step). T7 (#1107) is the one
template that changes the picture: a split screen with the first non-screen clip looped on top, the `screen` clips
(each under its own line) below, a stopwatch and a "STEP k/N" counter, and the captions in the band between the
halves. With no screen clip or no other clip it falls back to the usual full-frame layout.
"""

from __future__ import annotations

from pathlib import Path

from .edit_model import (
    _CLIP,
    ASS_HEAD,
    CAPTION_STYLE,
    CAPTIONS_ASS,
    CAPTIONS_SRT,
    HALF,
    MAX_SECONDS,
    MIN_LINE,
    PROMISE_SECONDS,
    STOPWATCH_TICK,
    Caption,
)
from .ffmpeg import FPS, HEIGHT, WIDTH
from .plan import ShortFolder


def clip_kind(path: Path) -> str:
    m = _CLIP.match(path.name)
    return m.group(2) if m else ""


def stopwatch_text(seconds: float) -> str:
    tenths = int(round(max(seconds, 0.0) * 10))
    return f"{tenths // 600}:{tenths // 10 % 60:02d}.{tenths % 10}"


def screen_window(kinds: list[str], spans: list[tuple[float, float]], total: float) -> tuple[float, float]:
    """(start, stop) of the stopwatch: the first screen line's start to the last one's end."""
    screens = [span for kind, span in zip(kinds, spans, strict=True) if kind == "screen"]
    return screens[0][0], min(screens[-1][1], total)


def t7_overlays(kinds: list[str], spans: list[tuple[float, float]], total: float) -> list[Caption]:
    """T7's headline, "STEP k/N" counter and stopwatch as ASS events. N is the number of screen clips; the clock
    starts at 0 when the first screen line starts and holds its final time from the end of the last one."""
    screens = [span for kind, span in zip(kinds, spans, strict=True) if kind == "screen"]
    n = len(screens)
    if not n:
        return []
    begin, stop = screen_window(kinds, spans, total)
    cx = WIDTH // 2
    out = [Caption(0.0, max(spans[0][1], MIN_LINE), f"{n} STEPS IN {PROMISE_SECONDS} SECONDS",
                   f"{{\\an8\\pos({cx},50)}}", "Head")]
    for k, (start, _end) in enumerate(screens, 1):
        until = screens[k][0] if k < n else total
        out.append(Caption(start, until, f"STEP {k}/{n}", f"{{\\an2\\pos({cx},{HEIGHT - 60})}}", "Step"))
    clock = f"{{\\an2\\pos({cx},{HALF - 10})}}"
    if begin > 0:
        out.append(Caption(0.0, begin, stopwatch_text(0), clock, "Clock"))
    ticks = max(1, int(round((stop - begin) / STOPWATCH_TICK)))
    for i in range(ticks):
        start = begin + i * STOPWATCH_TICK
        out.append(Caption(start, stop if i == ticks - 1 else start + STOPWATCH_TICK,
                           stopwatch_text(start - begin), clock, "Clock"))
    if total > stop:
        out.append(Caption(stop, total, stopwatch_text(stop - begin), clock, "Clock"))
    return out


def _ass_time(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _ass_text(text: str) -> str:
    """Plain text only: no override blocks or line-break codes from the script."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def _ass_rows(text: str) -> str:
    """Each row as plain text, joined by ASS line breaks."""
    return "\\N".join(_ass_text(row) for row in text.split("\n"))


def write_captions(folder: ShortFolder, caps: list[Caption], burned: list[Caption] | None = None,
                   style: str = CAPTION_STYLE) -> tuple[Path, Path]:
    """`captions.srt` from `caps`; `captions.ass` from `burned` (a template's look) or `caps`, in `style`."""
    ass = folder.path / CAPTIONS_ASS
    srt = folder.path / CAPTIONS_SRT
    ass.write_text(ASS_HEAD.replace("STYLE", style) + "".join(
        f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(c.end)},{c.style},,0,0,0,,{c.tags}{_ass_rows(c.text)}\n"
        for c in (caps if burned is None else burned)), encoding="utf-8")
    srt.write_text("".join(
        f"{i}\n{_srt_time(c.start)} --> {_srt_time(c.end)}\n{c.text}\n\n" for i, c in enumerate(caps, 1)),
        encoding="utf-8")
    return ass, srt


def _filter_path(path: Path) -> str:
    """A path inside an ffmpeg filter argument: forward slashes, the drive colon and quotes escaped."""
    return path.as_posix().replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def build_command(clips: list[Path], spans: list[tuple[float, float]], voice: Path, out: Path,
                  ass: Path | None) -> list[str]:
    args: list[str] = []
    for clip, (start, end) in zip(clips, spans, strict=True):
        args += ["-stream_loop", "-1", "-t", f"{end - start:.3f}", "-i", str(clip)]
    args += ["-i", str(voice)]
    scale = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},"
             f"fps={FPS},setsar=1,format=yuv420p")
    parts = [f"[{i}:v]{scale}[v{i}]" for i in range(len(clips))]
    joined = "".join(f"[v{i}]" for i in range(len(clips)))
    tail = f",ass='{_filter_path(ass)}'" if ass is not None else ""
    parts.append(f"{joined}concat=n={len(clips)}:v=1:a=0{tail}[v]")
    args += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", f"{len(clips)}:a",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k",
             "-shortest", "-t", f"{MAX_SECONDS:.0f}", "-movflags", "+faststart", str(out)]
    return args


def build_split_command(clips: list[Path], spans: list[tuple[float, float]], voice: Path, out: Path,
                        ass: Path | None, total: float) -> list[str]:
    """T7: the first non-screen clip looped on top, the screen clips below (black while a line has none), the
    captions band in between. Each clip is scaled to fit its half and padded, never stretched."""
    kinds = [clip_kind(c) for c in clips]
    top = next(c for c, k in zip(clips, kinds, strict=True) if k != "screen")
    fit = (f"scale={WIDTH}:{HALF}:force_original_aspect_ratio=decrease,"
           f"pad={WIDTH}:{HALF}:(ow-iw)/2:(oh-ih)/2:black,fps={FPS},setsar=1,format=yuv420p")
    args = ["-stream_loop", "-1", "-t", f"{total:.3f}", "-i", str(top)]
    parts = [f"[0:v]{fit}[top]"]
    segments, inputs = [], 1
    for i, (clip, kind, (start, end)) in enumerate(zip(clips, kinds, spans, strict=True)):
        if kind == "screen":
            args += ["-stream_loop", "-1", "-t", f"{end - start:.3f}", "-i", str(clip)]
            parts.append(f"[{inputs}:v]{fit}[b{i}]")
            inputs += 1
        else:
            parts.append(f"color=c=black:s={WIDTH}x{HALF}:r={FPS}:d={end - start:.3f},setsar=1,format=yuv420p[b{i}]")
        segments.append(f"[b{i}]")
    args += ["-i", str(voice)]
    tail = f",ass='{_filter_path(ass)}'" if ass is not None else ""
    parts += [f"{''.join(segments)}concat=n={len(segments)}:v=1:a=0[bottom]",
              f"color=c=black:s={WIDTH}x{HEIGHT}:r={FPS}:d={total:.3f},format=yuv420p[bg]",
              "[bg][top]overlay=0:0[halves]",
              f"[halves][bottom]overlay=0:{HEIGHT - HALF}{tail}[v]"]
    args += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", f"{inputs}:a",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k",
             "-shortest", "-t", f"{MAX_SECONDS:.0f}", "-movflags", "+faststart", str(out)]
    return args


def split_screen_ready(clips: list[Path]) -> str:
    """"" when a T7 split screen can be made from these clips; otherwise the note saying why not."""
    kinds = [clip_kind(c) for c in clips]
    if "screen" not in kinds:
        return "T7 needs a screen recording and there is none, so this Short uses the usual full-frame layout."
    if all(k == "screen" for k in kinds):
        return "T7 needs a character clip for the top half and there is none, so this Short uses the usual " \
               "full-frame layout."
    return ""
