"""The approve step (#845): run the auto checks, keep Dilshan's answers, and approve a Short only when all pass.

Everything is saved in the Short's own folder as `review.json`. An approval holds a fingerprint of the script,
the credits and the clips, and a SHA-256 of the video's bytes (#1053): if any of them changes afterwards, even
one byte of `short.mp4` with the same size and time, the approval no longer counts and the Short goes back to a
draft. An approval saved before the video hash existed counts as not approved. Standard library only: no
network, no Claude call.

Split (#1766): `review_model` (names, `ReviewKind`, `CheckResult`), `review_choice` (options A to C, cuts),
`review_checks` and `review_long` (the auto checks, `fingerprint`) and `review_answers` (the answers half of
`Review`). `video_hash`, `Review` and `approved_shorts` stay here, and every name that moved is imported back.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from . import dialogue, styles  # noqa: F401
from .longscript import affiliate_claims, chapters_of, tool_names, written_texts  # noqa: F401
from .plan import ShortFolder
from .policy import (  # noqa: F401
    CHECKLIST,
    LONG_OWNER_ITEMS,
    REQUIRED_IDS,
    T6_OPPONENTS,
    Check,
    PolicyItem,
    content_problems,
    said_problems,
)
from .review_answers import ReviewAnswersMixin
from .review_checks import (  # noqa: F401
    AUTO,
    _overlap,
    _words,
    check_content_rules,
    check_facts_sourced,
    check_licensed_media,
    check_not_repetitive,
    clips,
    credits,
    earlier,
)
from .review_choice import (  # noqa: F401
    _SHA_CACHE,
    choice_of,
    cut_blocker,
    file_sha256,
    full_video,
    has_choice,
    long_folder,
    media_matches,
    options_of,
)
from .review_long import (  # noqa: F401
    LONG_AUTO,
    check_long_content_rules,
    check_long_facts_sourced,
    check_long_licensed_media,
    check_long_not_repetitive,
    fingerprint,
)
from .review_model import (  # noqa: F401
    _CLIP,
    _LOCKS,
    _LOCKS_GUARD,
    _WORD,
    CHANGES_KEPT,
    CHUNK,
    HISTORY,
    LETTERS,
    LONG,
    LONG_CHANGED,
    LONG_GONE,
    LONG_ID,
    LONG_VIDEO,
    NO_LINK,
    OPTION_TITLE_MAX,
    OWN_KINDS,
    REVIEW,
    SAME_HOOK,
    SHORT,
    TOOL_OVERLAP,
    VIDEO,
    VOICE,
    YOUTUBE_ID,
    CheckResult,
    ReviewKind,
    _read_json,
    _script,
    folder_lock,
    log,
)
from .words import WORDS_JSON, read_words, script_words  # noqa: F401


def video_hash(folder: ShortFolder, kind: ReviewKind = SHORT) -> str:
    """SHA-256 of `short.mp4` (`long.mp4`), or "" when there is no video yet. Raises OSError when it can't be read."""
    h = hashlib.sha256()
    try:
        with open(folder.path / kind.video, "rb") as f:
            while chunk := f.read(CHUNK):
                h.update(chunk)
    except FileNotFoundError:
        return ""
    return h.hexdigest()


class Review(ReviewAnswersMixin):
    """`review.json` of one Short (or long video, `kind=LONG`): Dilshan's answers and the status ("draft" or
    "approved")."""

    def __init__(self, folder: ShortFolder, kind: ReviewKind = SHORT) -> None:
        self.folder = folder
        self.kind = kind
        self.path = folder.path / REVIEW
        data = _read_json(self.path)
        data = data if isinstance(data, dict) else {}
        answers = data.get("answers")
        self.answers: dict[str, bool] = {k: v for k, v in answers.items() if isinstance(v, bool)} \
            if isinstance(answers, dict) else {}
        self.status: str = data.get("status") if data.get("status") == "approved" else "draft"
        self.at: str = str(data.get("at") or "")
        self.print: str = str(data.get("fingerprint") or "")
        self.choice: str | None = data.get("choice") if data.get("choice") in LETTERS else None
        self.chosen_at: str = str(data.get("chosen_at") or "")
        changes = data.get("changes")
        self.changes: list[dict] = [c for c in changes if isinstance(c, dict)][-CHANGES_KEPT:] \
            if isinstance(changes, list) else []
        video = data.get("video_sha256")
        self.video: str | None = video if isinstance(video, str) else None  # None: approved before #1053

    def approved(self) -> bool:
        """Approved, and nothing has changed since: the fingerprint and the video's exact bytes, and option A, B or
        C is picked and the voice and video say it (#1052)."""
        if self.status != "approved" or self.video is None or self.print != fingerprint(self.folder, self.kind):
            return False
        if cut_blocker(self.folder):
            return False
        if self.kind.needs_choice and not (has_choice(self.folder) and media_matches(self.folder)):
            return False
        try:
            return self.video == video_hash(self.folder, self.kind)
        except OSError:  # can't read the video, so can't tell it's the approved one
            return False

    def approve(self, expected: str | None = None) -> bool:
        """Approve when an option is picked (option `expected`, when given), the voice and video say it, and every
        check passes. Returns False (and changes nothing) otherwise. Checks and write happen under the folder lock,
        so a phone tap can't land between them."""
        with folder_lock(self.folder.path):
            if expected is not None and choice_of(self.folder) != expected:
                return False
            if self.kind.needs_choice and not (has_choice(self.folder) and media_matches(self.folder)):
                return False
            if cut_blocker(self.folder) is not None:
                return False
            if not all(r.passed is True for r in self.results()):
                return False
            now = Review(self.folder, self.kind)
            self.choice, self.chosen_at, self.changes = now.choice, now.chosen_at, now.changes
            self.status = "approved"
            self.at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self.print = fingerprint(self.folder, self.kind)
            self.video = video_hash(self.folder, self.kind)
            self.write_locked()
        return True

    def save(self) -> None:
        """Write the status and answers. The pick and the change notes are taken from the file as it is now, so a
        phone tap saved while this review was open is never wiped (`youtube/preview.py` owns those fields)."""
        with folder_lock(self.folder.path):
            now = Review(self.folder, self.kind)
            self.choice, self.chosen_at, self.changes = now.choice, now.chosen_at, now.changes
            self.write_locked()


def approved_shorts(root: Path) -> list[ShortFolder]:
    """The upload queue: approved Shorts that haven't changed since, oldest first."""
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and (p / REVIEW).is_file())
    except OSError:
        return []
    return [f for f in map(ShortFolder, folders) if Review(f).approved()]
