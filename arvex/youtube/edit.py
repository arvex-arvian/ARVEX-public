"""Step 5 of a Short: put the clips, the voiceover and burned-in captions into one `short.mp4`.

Inputs, all in the Short's folder: `visuals/line-<n>-<kind>.mp4` (#844), `voice.wav` and `words.json` (#843), and
`script.json` for the spoken lines. If burning the captions fails (a missing font on the PC), the video is made
without them and the reason is returned, so the .srt still goes up with the Short.

Output: 1080x1920, 30 fps, H.264 + AAC, at most 60 seconds. Every ffmpeg call goes through `Runner`, so tests need
no ffmpeg. Text never reaches the log.

Split (#1766): `edit_model` (names, styles, result types), `edit_script` (what is read from the folder),
`edit_captions` (captions per template) and `edit_command` (caption files, T7 overlays, ffmpeg commands).
`make_short` stays here, and every name that moved is imported back.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

from . import dialogue, render, styles  # noqa: F401
from .edit_captions import (  # noqa: F401
    _wrap,
    captions,
    dialogue_captions,
    line_captions,
    pace_note,
    styled_captions,
    word_captions,
    words_by_line,
)
from .edit_command import (  # noqa: F401
    _ass_rows,
    _ass_text,
    _ass_time,
    _filter_path,
    _srt_time,
    build_command,
    build_split_command,
    clip_kind,
    screen_window,
    split_screen_ready,
    stopwatch_text,
    t7_overlays,
    write_captions,
)
from .edit_model import (  # noqa: F401
    _CLIP,
    _STYLE,
    ASS_HEAD,
    ASS_HEADER,
    CAPTION_MAX_CHARS,
    CAPTION_STYLE,
    CAPTIONS_ASS,
    CAPTIONS_SRT,
    CUT_CAPTION_STYLE,
    CUT_HOOK_SECONDS,
    CUT_HOOK_STYLE,
    CUT_HOOK_WRAP,
    DIALOGUE_COLOURS,
    EDIT_TIMEOUT,
    HALF,
    MAX_SECONDS,
    MIN_LINE,
    PACE_OFF,
    PROMISE_SECONDS,
    SAID_FAILED,
    SAID_NO_CLIPS,
    SAID_NO_VOICE,
    SHORT_MP4,
    STOPWATCH_TICK,
    T1_FADE,
    T1_WRAP,
    T2_MAX_CHARS,
    T2_WORDS,
    T5_MAX_CHARS,
    T5_WORDS,
    T7,
    T7_OVERLAY_STYLES,
    TEMPLATE_STYLES,
    WORDS_PER_CAPTION,
    Caption,
    EditError,
    EditResult,
)
from .edit_script import (  # noqa: F401
    clips_in,
    even_spans,
    hook_caption,
    is_cut,
    is_raw,
    line_spans,
    script_speakers,
    script_style,
    spoken_lines,
)
from .ffmpeg import FPS, HEIGHT, WIDTH, FfmpegError, Runner, run_ffmpeg  # noqa: F401
from .plan import ShortFolder
from .voiceover import VOICE_WAV
from .words import WORDS_JSON, Word, read_words, script_words  # noqa: F401

log = logging.getLogger(__name__)


async def make_short(folder: ShortFolder, runner: Runner = run_ffmpeg, timeout: float = EDIT_TIMEOUT) -> EditResult:
    """Make `short.mp4`. Raises EditError (spoken) when something is missing, FfmpegError when ffmpeg fails."""
    voice = folder.path / VOICE_WAV
    if not voice.is_file():
        raise EditError(SAID_NO_VOICE)
    clips = clips_in(folder)
    if not clips:
        raise EditError(SAID_NO_CLIPS)
    try:
        words = read_words(folder.path / WORDS_JSON)
        total = float(json.loads((folder.path / WORDS_JSON).read_text(encoding="utf-8")).get("seconds") or 0.0)
    except (OSError, ValueError, TypeError):
        raise EditError(SAID_NO_VOICE) from None
    total = min(MAX_SECONDS, total or (words[-1].end if words else 0.0))
    if total <= 0:
        raise EditError(SAID_NO_VOICE)
    cut = is_cut(folder)
    one_clip = cut or is_raw(folder)  # a raw-clips edit (#2083) is one clip too, with no on-screen hook
    lines = [] if one_clip else spoken_lines(folder)
    notes: list[str] = []
    if one_clip:  # one clip for the whole video
        clips = clips[:1]
        spans = even_spans(1, total)
    elif lines and len(lines) == len(clips):
        spans = line_spans(lines, words, total)
    else:
        spans = even_spans(len(clips), total)
        notes.append(f"{len(clips)} clips for {len(lines)} spoken lines, so each clip gets an even share.")
    template, pace = script_style(folder)
    if note := pace_note(template, pace, spans):
        notes.append(note)
    speakers = script_speakers(folder, lines) if template == dialogue.TEMPLATE else None
    split = template == T7 and not one_clip
    if split and (why := split_screen_ready(clips)):
        notes.append(why)
        split, template = False, None
    style, burned = styled_captions(template, lines, words, speakers)
    if template == dialogue.TEMPLATE and speakers is None:
        notes.append("The speakers don't match the lines, so the captions have no speaker names.")
    # A dialogue's subtitle file says who is talking too: its labelled lines, not the 3-word chunks (colour is
    # only in the burned-in .ass; .srt colours aren't shown everywhere).
    subtitles = burned if speakers else captions(words)
    if cut:
        style = CUT_CAPTION_STYLE + "\n" + CUT_HOOK_STYLE
        burned = [*burned, *hook_caption(folder, total)]
    if split:
        kinds = [clip_kind(c) for c in clips]
        burned = [*burned, *t7_overlays(kinds, spans, total)]
        begin, stop = screen_window(kinds, spans, total)
        if stop - begin > PROMISE_SECONDS * 1.1:
            notes.append(f"The steps take {round(stop - begin)} seconds, not {PROMISE_SECONDS}. Cut a step.")
    ass, _srt = write_captions(folder, subtitles, burned, style)

    def command(captioned: Path | None) -> list[str]:
        if split:
            return build_split_command(clips, spans, voice, tmp, captioned, total)
        return build_command(clips, spans, voice, tmp, captioned)

    out = folder.path / SHORT_MP4
    tmp = folder.path / ".short.tmp.mp4"
    burned = True
    try:
        try:
            await runner(command(ass), timeout)
        except FfmpegError as exc:
            log.warning("Burning the captions failed (%s); making the Short without them", exc)
            tmp.unlink(missing_ok=True)
            burned = False
            notes.append("The captions couldn't be burned in, so they go up as a captions file instead.")
            await runner(command(None), timeout)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise FfmpegError("ffmpeg made no video")
        (folder.path / render.RENDER).unlink(missing_ok=True)  # the old record never stands for the new video
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    await asyncio.to_thread(render.save, out)  # what full quality is, for the upload check (#1492)
    return EditResult(out, total, len(clips), burned, notes)
