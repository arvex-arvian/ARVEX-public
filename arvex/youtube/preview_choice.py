"""Picking option A, B or C of a Short and keeping Dilshan's change notes (#1052), split out of `preview.py`
(#1767). `from arvex.youtube.preview import X` still works for every name here."""

from __future__ import annotations

from pathlib import Path

from . import dialogue
from .plan import ShortFolder
from .preview_base import SCRIPT, _now, _write_atomic, script_of
from .review import CHANGES_KEPT, LETTERS, Review, choice_of, folder_lock, has_choice, options_of
from .upload import UPLOADED

NOTE_MAX = 500
_WAITING: dict[str, bool] = {}  # shorts root -> its newest Short waits for a pick; memory only, for match()


class NoOptions(Exception):
    """The Short has no options A to C (an old Short), or they are broken."""


class AlreadyUploaded(Exception):
    """The Short is already on YouTube, so its hook and title stay as they went up."""


def choose(folder: ShortFolder, letter: str) -> bool:
    """Pick option `letter`: its hook and title go into `script.json`, then the pick into `review.json`.
    Returns True when this undid an approval. Raises NoOptions for a Short without whole options, AlreadyUploaded
    once it is on YouTube, ValueError for a letter that isn't A, B or C, and OSError when a file couldn't be
    written. A pick that changes the hook leaves an earlier voiceover and video stale: `review.media_matches`
    keeps the Short from approval until both are made again."""
    if letter not in LETTERS:
        raise ValueError("not A, B or C")
    with folder_lock(folder.path):
        script = script_of(folder)
        options = options_of(script)
        if options is None:
            raise NoOptions("this Short has no options")
        if (folder.path / UPLOADED).exists():
            raise AlreadyUploaded("this Short is already on YouTube")
        review = Review(folder)
        was_approved = review.approved()
        picked = options[letter]
        if (script.get("hook"), script.get("title")) != (picked["hook"], picked["title"]):
            script["hook"], script["title"] = picked["hook"], picked["title"]
            if "lines" in script:  # a T6 dialogue's readable mirror follows the new opening line
                script["lines"] = dialogue.mirror(script)
            # first: a crash between the two leaves no pick, not a wrong one. Not rewritten when nothing changes, so a
            # cut's video (newer than script.json) isn't made stale by picking the option it already shows (#1115).
            _write_atomic(folder.path / SCRIPT, script)
        if review.status == "approved":
            review.status, review.print = "draft", ""  # the fingerprint already changed; say so in the file too
        review.choice, review.chosen_at = letter, _now()
        review.write_locked()
    root = folder.path.parent
    set_waiting(root, waiting(ShortFolder.latest(root)))  # a pick on an older Short leaves the newest one waiting
    return was_approved


def ask_changes(folder: ShortFolder, note: str, source: str) -> None:
    """Keep Dilshan's change note (the last CHANGES_KEPT). The Short stays as it is. ValueError for an empty or
    too long note, OSError when it couldn't be saved."""
    note = " ".join(str(note).split())
    if not note or len(note) > NOTE_MAX:
        raise ValueError("the note is empty or too long")
    with folder_lock(folder.path):
        review = Review(folder)
        review.changes = [*review.changes, {"at": _now(), "note": note,
                                            "from": "phone" if source == "phone" else "voice"}][-CHANGES_KEPT:]
        review.write_locked()


def picked(folder: ShortFolder) -> str | None:
    """The letter Dilshan picked, while it still holds (see `review.has_choice`), else None."""
    return choice_of(folder) if has_choice(folder) else None


def waiting(folder: ShortFolder | None) -> bool:
    """The Short has whole options and no valid pick yet (reads files: call it in a thread)."""
    return folder is not None and options_of(script_of(folder)) is not None and not has_choice(folder)


def set_waiting(root: Path, value: bool) -> None:
    _WAITING[str(root)] = value


def is_waiting(root: Path) -> bool:
    """From memory only, so a voice match never touches the disk."""
    return _WAITING.get(str(root), False)
