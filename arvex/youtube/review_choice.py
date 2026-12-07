"""Options A to C and cuts, for the approve step, moved out of `review.py` (#1766).

Options A to C (#1052): a new draft carries three hook-and-title options in `script.json`, and Dilshan's pick is
`choice` in `review.json`. No pick, no approval: `approve()` and `approved()` both refuse a Short whose choice is
missing, whose options are missing or broken (old Shorts), or whose hook or title no longer match the pick. That
one check covers the review, the upload and the autopilot's OK queue. The voiceover and the video speak the hook in
`script.json` as it was when they were made, so `media_matches` also blocks approval after a pick that changed the
hook, until the Short is voiced and edited again.

A Short cut from a long video (#1115) waits for the long video's YouTube link and its unchanged file
(`cut_blocker`).
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

from .plan import ShortFolder
from .review_model import (
    CHUNK,
    LETTERS,
    LONG_CHANGED,
    LONG_GONE,
    LONG_ID,
    NO_LINK,
    OPTION_TITLE_MAX,
    REVIEW,
    VIDEO,
    VOICE,
    YOUTUBE_ID,
    _read_json,
    _script,
)
from .words import WORDS_JSON, read_words, script_words


def options_of(script: dict) -> dict[str, dict[str, str]] | None:
    """The options A, B and C of a script, each {"hook", "title"}, or None when they are missing or broken."""
    raw = script.get("options")
    if not isinstance(raw, dict) or sorted(raw) != list(LETTERS):
        return None
    found: dict[str, dict[str, str]] = {}
    for letter in LETTERS:
        option = raw[letter]
        if not isinstance(option, dict):
            return None
        hook, title = option.get("hook"), option.get("title")
        if not (isinstance(hook, str) and hook.strip() and isinstance(title, str)
                and 1 <= len(title.strip()) <= OPTION_TITLE_MAX):
            return None
        found[letter] = {"hook": hook.strip(), "title": title.strip()}
    return found


def choice_of(folder: ShortFolder) -> str | None:
    data = _read_json(folder.path / REVIEW)
    choice = data.get("choice") if isinstance(data, dict) else None
    return choice if choice in LETTERS else None


def has_choice(folder: ShortFolder) -> bool:
    """Dilshan picked A, B or C, the options are whole, and the script still holds that option's hook and title."""
    choice = choice_of(folder)
    if choice is None:
        return False
    script = _script(folder)
    options = options_of(script)
    if options is None:
        return False
    picked = options[choice]
    return script.get("hook") == picked["hook"] and script.get("title") == picked["title"]


def media_matches(folder: ShortFolder) -> bool:
    """The voiceover (`words.json`) speaks the script as it is now, and `short.mp4` was made after it. True when
    neither is made yet. False once a pick changed the hook after they were made, until both are made again."""
    path = folder.path
    if not any((path / name).exists() for name in (VOICE, WORDS_JSON, VIDEO)):
        return True
    script = _script(folder)
    point = script.get("point") if isinstance(script.get("point"), list) else []
    on_screen = script.get("hook_on_screen") is True  # a cut: the hook is text on the picture, not spoken (#1115)
    lines = [*point, script.get("end_line")] if on_screen else [script.get("hook"), *point, script.get("end_line")]
    wanted = [w for line in lines if isinstance(line, str) for w in script_words(" ".join(line.split()))]
    try:
        spoken = [w.word for w in read_words(path / WORDS_JSON)]
        voiced_at = (path / WORDS_JSON).stat().st_mtime_ns
        video_at = (path / VIDEO).stat().st_mtime_ns if (path / VIDEO).exists() else None
    except (OSError, ValueError):
        return False
    if on_screen:  # the hook is burned into short.mp4, so the video must be newer than script.json
        try:
            return spoken == wanted and video_at is not None and video_at >= (path / "script.json").stat().st_mtime_ns
        except OSError:
            return False
    return spoken == wanted and (video_at is None or video_at >= voiced_at)


def long_folder(folder: ShortFolder) -> tuple[Path, str] | None:
    """(the long video's folder, its id) for a cut Short, from `script.json` `cut_from.id`; None for any other
    Short or an id that isn't a plain `<date>-<slug>` name. The long videos sit in `nova/long/` next to `shorts/`."""
    script = _script(folder)
    cut_from = script.get("cut_from") if script.get("kind") == "cut" else None
    long_id = cut_from.get("id") if isinstance(cut_from, dict) else None
    if not isinstance(long_id, str) or not LONG_ID.fullmatch(long_id):
        return None
    return folder.path.parent.parent / "nova" / "long" / long_id, long_id


def full_video(folder: ShortFolder) -> tuple[str | None, datetime | None]:
    """(`https://youtu.be/<id>`, the long video's publish time) from the long video's `uploaded.json`, or
    (None, None) when it isn't uploaded yet or the file is unreadable: a link without a usable time can't promise
    the Short never goes public first."""
    found = long_folder(folder)
    data = _read_json(found[0] / "uploaded.json") if found else None
    if not isinstance(data, dict):
        return None, None
    video_id = data.get("video_id")
    try:
        publish_at = datetime.fromisoformat(str(data.get("publish_at")))
    except ValueError:
        return None, None
    if not isinstance(video_id, str) or not YOUTUBE_ID.fullmatch(video_id) or publish_at.tzinfo is None:
        return None, None
    return f"https://youtu.be/{video_id}", publish_at


_SHA_CACHE: dict[str, tuple[int, int, str]] = {}


def file_sha256(path: Path) -> str:
    """SHA-256 of a (long) file, kept until its size or time changes. Raises OSError when it can't be read."""
    st = path.stat()
    key = str(path)
    cached = _SHA_CACHE.get(key)
    if cached and cached[:2] == (st.st_size, st.st_mtime_ns):
        return cached[2]
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    _SHA_CACHE[key] = (st.st_size, st.st_mtime_ns, h.hexdigest())
    return h.hexdigest()


def cut_blocker(folder: ShortFolder) -> str | None:
    """Why a Short cut from a long video (#1115) can't be approved or uploaded: the long video has no YouTube link
    yet, or its file changed since the cut. None for every other Short, and for a cut that is clear."""
    found = long_folder(folder)
    if found is None:
        return None
    if full_video(folder)[0] is None:
        return NO_LINK
    cut_from = _script(folder).get("cut_from")
    wanted = cut_from.get("video_sha256") if isinstance(cut_from, dict) else None
    try:
        now = file_sha256(found[0] / "long.mp4")
    except OSError:
        return LONG_GONE
    return None if wanted == now else LONG_CHANGED
