"""A Short cut from the week's long Nova video (#1115): the Sunday Short, plan A (0 Veo credits, nothing filmed).

`make_cut` finds `data/youtube/nova/long/<date>-<slug>/` (read only: `long.mp4`, `words.json` v1, `timeline.json`
v1 with each chapter's `text`, `start` and `end`, `script.json` facts, and `uploaded.json` once the long video is on
YouTube; nothing is ever written into that folder), has Claude pick one self-contained tip as **sentence numbers**,
and makes an ordinary Short folder: one clip `visuals/line-1-cut.mp4` (the 16:9 scene fills the width in the middle
over a blurred copy of itself, so the corner host and the on-screen text stay whole), `voice.wav` (the long video's
own audio for that span, 30 ms fades), `words.json` re-based to 0, `script.json` (`kind: "cut"`, `channel: "nova"`),
then `edit.make_short` burns the captions and the on-screen hook into `short.mp4`. Review, preview, push, the OK
queue and the upload are the Shorts' own; `review.cut_blocker` holds a cut back until the long video has a YouTube
link. Nothing here uploads or posts: the pinned comment is only shown on the preview page.

Claude gets the transcript as numbered sentences, as data, and returns numbers only, so a cut can never land
mid-word. Its reply is checked (`pick_problems`), with one fix pass, else "nothing saved". Every ffmpeg call goes
through `Runner`, so tests need no ffmpeg. Transcript text never reaches the log.

Split (#1766): `cut_model` (names, prompts, shapes), `cut_find` (the long video and its sentences), `cut_pick`
(Claude's pick) and `cut_make` (cutting). `cut_state` stays here, and every name that moved is imported back.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from . import styles  # noqa: F401
from .cut_find import _load, already_cut, sentences, this_weeks_long, transcript  # noqa: F401
from .cut_make import (  # noqa: F401
    _frames,
    _save,
    _script_md,
    audio_command,
    cut_facts,
    cut_points,
    make_cut,
    new_folder,
    rebased,
    reframe_command,
    slugify,
)
from .cut_model import (  # noqa: F401
    _SENTENCE_END,
    _UNSAFE,
    CLIP,
    CUT_FIX,
    CUT_SYSTEM,
    CUT_TIMEOUT,
    FADE,
    HOOK_MAX,
    LEAD_PAD,
    LINK_WORDS,
    LONG_WINDOW_DAYS,
    MAX_SECONDS,
    MIN_SECONDS,
    PICK_TIMEOUT,
    RATE,
    REFRAME,
    SAID_NO_TIP,
    SAID_UNREACHABLE,
    TAIL_PAD,
    Brain,
    Chapter,
    Clock,
    CutError,
    CutResult,
    LongSource,
    Pick,
    Sentence,
    _read_json,
    _write_atomic,
    log,
    long_root,
)
from .cut_pick import _ask, parse_pick, pick, pick_problems  # noqa: F401
from .edit import SHORT_MP4, EditResult, make_short  # noqa: F401
from .ffmpeg import FPS, Runner, run_ffmpeg  # noqa: F401
from .plan import SCRIPT, ShortFolder  # noqa: F401
from .policy import content_problems, said_problems  # noqa: F401
from .review import (  # noqa: F401
    LETTERS,
    LONG_ID,
    OPTION_TITLE_MAX,
    REVIEW,
    Review,
    cut_blocker,
    file_sha256,
    options_of,
)
from .upload import UPLOADED
from .voiceover import VOICE_WAV  # noqa: F401
from .words import WORDS_JSON, Word, read_words, script_words, to_json, write_words  # noqa: F401

# --- state, for "is the Sunday Short ready?" ---

NOT_CUT, MAKING, READY, PICKED, APPROVED, BLOCKED, UPLOADED_STATE, NO_LONG, BROKEN = (
    "not cut", "not finished", "ready", "picked", "approved", "blocked", "uploaded", "no long video", "broken")


def cut_state(shorts_root: Path, today: date) -> tuple[str, str]:
    """(state, detail) of this week's cut, worked out from the files: no long video this week, not cut, not
    finished, ready (waiting for a pick), picked, blocked (detail says why), approved or uploaded."""
    try:
        src = this_weeks_long(long_root(shorts_root), today)
    except CutError as exc:
        return BROKEN, str(exc)
    if src is None:
        return NO_LONG, ""
    folder = already_cut(shorts_root, src.id)
    if folder is None:
        return NOT_CUT, ""
    if (folder.path / UPLOADED).exists():
        return UPLOADED_STATE, ""
    if not (folder.path / SHORT_MP4).is_file():
        return MAKING, ""
    if why := cut_blocker(folder):
        return BLOCKED, why
    review = Review(folder)
    if review.approved():
        return APPROVED, ""
    return (PICKED if review.choice else READY), ""
