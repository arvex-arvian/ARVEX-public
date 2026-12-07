"""`MeetingNotes`: save and find meeting notes (#358), moved out of `store.py` (#1740).

One Markdown file per meeting in ``data/meetings/``, plus an index row. Everything stays on this PC: no upload,
no sync. A ``MeetingNotes`` is for one thread at a time (it owns a ``Store``); callers on the asyncio loop run
each call on one worker thread. Deleting lives in `store_delete`. Nothing here logs transcript text.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from ..store import Store
from .store_delete import NotesDeleteMixin
from .store_model import _SECONDS, MAX_COPIES, SavedMeeting, _matches, _meeting, render, slugify
from .summary_model import MeetingSummary
from .summary_rough import spoken_words
from .transcript_lines import TranscriptLine


class MeetingNotes(NotesDeleteMixin):
    def __init__(self, store: Store, folder: Path) -> None:
        self.store = store
        self.folder = folder

    def _inside(self, name: str) -> Path:
        """The path of ``name`` in the folder; raises ValueError if it would land anywhere else."""
        path = (self.folder / name).resolve()
        if path.parent != self.folder.resolve():
            raise ValueError("notes file outside the meetings folder")
        return path

    def path_of(self, meeting: SavedMeeting) -> Path:
        return self._inside(meeting.file)

    def save(self, topic: str, start: datetime, end: datetime, local_only: bool, summary: MeetingSummary,
             lines: list[TranscriptLine]) -> SavedMeeting | None:
        """Write the file and the index row. None if nobody said a word. Raises OSError or sqlite3.Error."""
        if spoken_words(lines) == 0:
            return None
        slug = slugify(topic)
        text = render(topic, start, end, summary, lines)
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = f"{start:%Y-%m-%d-%H%M}-{slug}"
        for number in range(1, MAX_COPIES + 1):
            name = f"{stamp}.md" if number == 1 else f"{stamp}-{number}.md"
            path = self._inside(name)
            try:
                handle = path.open("x", encoding="utf-8", newline="\n")  # "x": never overwrite another meeting
            except FileExistsError:
                continue
            break
        else:
            raise OSError("too many notes with the same name")
        try:
            with handle:
                handle.write(text)
            self.store.execute(
                "INSERT INTO meetings (file, topic, slug, start_at, end_at, local_only, action_items, summary_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name, topic, slug, start.strftime(_SECONDS), end.strftime(_SECONDS), int(local_only),
                 len(summary.action_items), json.dumps(summary.to_dict())))
        except BaseException:
            path.unlink(missing_ok=True)  # no half-saved meeting: a file without a row is never found again
            raise
        return SavedMeeting(name, topic, slug, start, end, local_only, len(summary.action_items), summary)

    def on_day(self, day: date, before_noon: bool = False) -> list[SavedMeeting]:
        """Meetings that started on ``day``, oldest first."""
        rows = self.store.execute(
            "SELECT * FROM meetings WHERE start_at >= ? AND start_at < ? ORDER BY start_at, id",
            (f"{day:%Y-%m-%d}T00:00:00", f"{day + timedelta(days=1):%Y-%m-%d}T00:00:00"))
        found = [_meeting(r) for r in rows if self._present(r["file"])]
        return [m for m in found if m.start.hour < 12] if before_noon else found

    def latest(self) -> SavedMeeting | None:
        for row in self.store.execute("SELECT * FROM meetings ORDER BY start_at DESC, id DESC"):
            if self._present(row["file"]):
                return _meeting(row)
        return None

    def named(self, name: str) -> SavedMeeting | None:
        """The newest meeting whose topic or slug is ``name`` (or contains all its words)."""
        wanted = slugify(name)
        for row in self.store.execute("SELECT * FROM meetings ORDER BY start_at DESC, id DESC"):
            if _matches(row["slug"], wanted) and self._present(row["file"]):
                return _meeting(row)
        return None

    def _present(self, name: str) -> bool:
        """True if the meeting's file is still in the folder: deleting the file forgets the meeting by voice."""
        try:
            return self._inside(name).is_file()
        except ValueError:
            return False

    def slugs(self) -> set[str]:
        return {r["slug"] for r in self.store.execute("SELECT DISTINCT slug FROM meetings")}
