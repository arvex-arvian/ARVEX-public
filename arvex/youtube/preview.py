"""Options A to C and the phone preview of one Short (#1052). Standard library only: no network, no Claude call.

- `short_folder(root, id)` turns the id from a phone request into a Short folder, or None. The request never names
  a file: the preview is built here from the fixed files `script.json`, `words.json` and `credits.json`, and the
  video is always `short.mp4`, never a symlink.
- `choose(folder, "B")` writes the pick to `review.json` and copies that option's hook and title into
  `script.json`, so the fingerprint changes and any earlier approval is stale. Picking never approves anything.
- `ask_changes(folder, note, source)` keeps Dilshan's note in `review.json`. The Short stays a draft and nothing is
  redrafted. Notes are data: never logged, never sent to Claude.
- `claim_push(root, id)` lets one "Short ready" push through per Short every 10 minutes, across restarts. The
  "Storyboard ready" push (#1064) claims `<id>#storyboard`, so it never swallows the later "Short ready" push.

The phone server and the voice commands run in one process, so `review.folder_lock` keeps their writes apart.

The preview pages and the video files live here; the ids and file helpers (`preview_base`), the pick and the notes
(`preview_choice`) and the links and pushes (`preview_push`) were split out (#1767). Every name that moved is
imported back, so `from arvex.youtube.preview import X` works.
"""

from __future__ import annotations

from pathlib import Path

from . import dialogue, storyboard
from .guide import planned_comment
from .longedit import CAPTIONS, DESCRIPTION, LONG_VIDEO_MAX, stamp
from .longvoice import TIMELINE, read_timeline
from .plan import ShortFolder
from .preview_base import (  # noqa: F401
    FOLDER_RE,
    NO_CHANNEL,
    SCRIPT,
    _now,
    _read,
    _text,
    _write_atomic,
    channel_of,
    script_of,
    short_folder,
)
from .preview_choice import (  # noqa: F401
    _WAITING,
    NOTE_MAX,
    AlreadyUploaded,
    NoOptions,
    ask_changes,
    choose,
    is_waiting,
    picked,
    set_waiting,
    waiting,
)
from .preview_push import (  # noqa: F401
    _HOST,
    _PUSH_LOCK,
    PUSH_GAP,
    PUSHED,
    PUSHED_KEPT,
    QUESTION_MAX,
    claim_push,
    long_push_link,
    long_push_text,
    push_link,
    push_text,
    storyboard_push_text,
)
from .review import (  # noqa: F401
    LETTERS,
    LONG,
    LONG_VIDEO,
    VIDEO,
    Review,
    credits,
    cut_blocker,
    full_video,
    long_folder,
    media_matches,
    options_of,
)
from .upload import AI_NOTE
from .words import WORDS_JSON, read_words

VIDEO_MAX = 60 * 1024 * 1024  # a 10-25 MB Short, with room to spare; bigger is refused, not streamed


def video_file(folder: ShortFolder) -> Path | None:
    """`short.mp4` of the Short when it is a real file inside its folder and not too big, else None."""
    path = folder.path / VIDEO
    try:
        if path.is_symlink() or not path.is_file() or path.resolve().parent != folder.path.resolve():
            return None
        return path if 0 < path.stat().st_size <= VIDEO_MAX else None
    except OSError:
        return None


def _captions(folder: ShortFolder) -> str | None:
    try:
        words = read_words(folder.path / WORDS_JSON)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return " ".join(w.word for w in words) or None


def preview(folder: ShortFolder) -> dict:
    """What the phone's preview page shows, built from the Short's own files only."""
    script = script_of(folder)
    point = script.get("point") if isinstance(script.get("point"), list) else []
    review = Review(folder)
    current = media_matches(folder)  # after a pick that changed the hook, the old captions and video say the old one
    return {
        "id": folder.path.name,
        "channel": channel_of(script),
        "topic": _text(script.get("topic"), 120),
        "options": options_of(script),
        "choice": picked(folder),
        "script": {"hook": _text(script.get("hook")), "point": [_text(p) for p in point if isinstance(p, str)],
                   "end_line": _text(script.get("end_line")), "speakers": dialogue.preview_speakers(script)},
        "captions": _captions(folder) if current else None,
        "credits": [{"line": c.get("line") if isinstance(c.get("line"), int) else None,
                     "who": _text(c.get("author"), 80), "licence": _text(c.get("licence"), 80),
                     "link": _text(c.get("link"), 300)} for c in credits(folder)],
        "ai_label": AI_NOTE,
        "video": current and video_file(folder) is not None,
        "changes": len(review.changes),
        "storyboard": storyboard.preview_of(folder),  # None for a Short without one (#1064)
        "full_video": full_video_block(folder),
        "pinned_comment": planned_comment(folder),  # for Dilshan to post and pin in Studio; nothing here posts it
    }


def full_video_block(folder: ShortFolder) -> dict | None:
    """For a Short cut from a long video (#1115): the link for the pinned comment ("Full video: <link>", which
    Dilshan posts and pins himself) and when the long video goes public, or why it can't be approved. None for any
    other Short. Nothing here posts anything."""
    if long_folder(folder) is None:
        return None
    link, long_at = full_video(folder)
    return {"link": link, "long_at": long_at.astimezone().strftime("%a %d %b, %H:%M") if long_at else "",
            "blocker": cut_blocker(folder)}


# --- long videos (#1114): the same safe ids, files and push, with their own video route and size cap ---

TEXT_MAX = 100_000  # the description and captions are shown whole, but never more than this


def long_video_file(folder: ShortFolder) -> Path | None:
    """`long.mp4` of the long video when it is a real file inside its folder and not over LONG_VIDEO_MAX, else None
    (a bigger one is refused, never cut short)."""
    path = folder.path / LONG_VIDEO
    try:
        if path.is_symlink() or not path.is_file() or path.resolve().parent != folder.path.resolve():
            return None
        return path if 0 < path.stat().st_size <= LONG_VIDEO_MAX else None
    except OSError:
        return None


def _long_text(folder: ShortFolder, name: str) -> str:
    path = folder.path / name
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        return path.read_text(encoding="utf-8")[:TEXT_MAX]
    except (OSError, UnicodeDecodeError):
        return ""


def long_preview(folder: ShortFolder) -> dict:
    """What the phone shows for a long video, built from its own files only. There is nothing to approve here:
    approval is a spoken yes at the PC."""
    script = script_of(folder)
    try:
        chapters = [{"start": stamp(c.start), "title": _text(c.title, 80), "kind": c.kind}
                    for c in read_timeline(folder.path / TIMELINE).chapters]
    except (OSError, ValueError):
        chapters = []
    return {
        "id": folder.path.name,
        "channel": channel_of(script),
        "topic": _text(script.get("topic"), 120),
        "title": _text(script.get("title"), 120),
        "chapters": chapters,
        "description": _long_text(folder, DESCRIPTION),
        "captions": _long_text(folder, CAPTIONS),
        "credits": [{"who": _text(c.get("author"), 80), "licence": _text(c.get("licence"), 80),
                     "link": _text(c.get("link"), 300)} for c in credits(folder)],
        "ai_label": AI_NOTE,
        "video": long_video_file(folder) is not None,
        "approved": Review(folder, LONG).approved(),
    }
