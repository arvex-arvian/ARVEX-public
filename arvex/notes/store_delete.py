"""Deleting saved meeting notes (#360), moved out of `store.py` (#1740).

One meeting, all of them, the old ones, or by age when ARVEX starts (``prune``, only with
``ARVEX_NOTES_KEEP_DAYS`` set). A delete unlinks the ``.md`` first, then the index row, then the meeting's audio:
once the file is gone the meeting is already hidden, so a failure halfway never leaves a transcript behind. Only
``*.wav`` files are ever removed from an audio folder, never a whole tree, and every path must resolve directly
inside the meetings folder. Nothing here logs transcript text.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

from .store_model import _SECONDS, SavedMeeting, slugify

log = logging.getLogger("arvex.notes.store")  # the same logger name as before the split


class NotesDeleteMixin:
    """The delete half of `MeetingNotes`: it uses the class's ``store``, ``folder``, ``_inside`` and ``_present``."""

    def count(self) -> int:
        """Notes still present on disk (what "delete all meeting notes" would remove)."""
        return sum(1 for r in self.store.execute("SELECT file FROM meetings") if self._present(r["file"]))

    def delete(self, meeting: SavedMeeting) -> bool:
        """Delete one meeting: its file, then its row, then its audio. False if the path is refused.
        Raises OSError when the file can't be removed (open in an editor): then nothing more is touched."""
        if not self._delete_file(meeting.file):
            return False
        self.store.execute("DELETE FROM meetings WHERE file = ?", (meeting.file,))
        # The audio folder is named like capture.meeting_dir: slugify("<YYYYMMDD-HHMM>-<topic>"), and its
        # minute can be one earlier than the saved start.
        stamp = meeting.start.replace(second=0, microsecond=0)
        names = {slugify(f"{minute:%Y%m%d-%H%M}-{meeting.topic}") for minute in (stamp, stamp - timedelta(minutes=1))}
        for folder in self._audio_folders():
            if folder.name in names:
                self._remove_wavs(folder)
        return True

    def delete_all(self) -> int:
        """Delete every meeting and all saved audio. Returns how many notes were removed. A refused path
        keeps its row; an OSError stops at that file, keeping it and the rest."""
        removed = 0
        for row in self.store.execute("SELECT id, file FROM meetings ORDER BY id"):
            present = self._present(row["file"])
            if not self._delete_file(row["file"]):
                continue
            self.store.execute("DELETE FROM meetings WHERE id = ?", (row["id"],))
            removed += int(present)
        for folder in self._audio_folders():
            self._remove_wavs(folder)
        return removed

    def count_older(self, now: datetime, keep_days: int) -> int:
        """Notes on disk that started more than ``keep_days`` before ``now`` (what "delete old meeting notes"
        would remove)."""
        cutoff = (now - timedelta(days=keep_days)).strftime(_SECONDS)
        rows = self.store.execute("SELECT file FROM meetings WHERE start_at < ?", (cutoff,))
        return sum(1 for r in rows if self._present(r["file"]))

    def prune(self, now: datetime, keep_days: int, audio_hours: float = 24.0) -> tuple[int, int]:
        """Delete notes that started more than ``keep_days`` before ``now`` (and rows whose file is gone), and
        ``*.wav`` files older than ``audio_hours``. ``keep_days`` 0 or less keeps every note. Returns (notes,
        wav files) removed."""
        cutoff = (now - timedelta(days=max(keep_days, 0))).strftime(_SECONDS)
        notes = 0
        for row in self.store.execute("SELECT id, file, start_at FROM meetings ORDER BY id"):
            present = self._present(row["file"])
            if present and (keep_days <= 0 or row["start_at"] >= cutoff):
                continue
            try:
                if not self._delete_file(row["file"]):
                    continue
            except OSError as exc:
                log.warning("An old meeting notes file couldn't be removed (%s)", type(exc).__name__)
                continue
            self.store.execute("DELETE FROM meetings WHERE id = ?", (row["id"],))
            notes += int(present)
        oldest = now.timestamp() - audio_hours * 3600
        wavs = sum(self._remove_wavs(folder, older_than=oldest) for folder in self._audio_folders())
        return notes, wavs

    def _delete_file(self, name: str) -> bool:
        """Unlink one notes file (missing is fine). False when the path is refused; raises OSError."""
        try:
            path = self._inside(name)
        except ValueError as exc:
            log.warning("Refused to delete a notes file (%s)", type(exc).__name__)
            return False
        if path.suffix != ".md" or path.is_symlink():
            log.warning("Refused to delete a notes file that isn't a plain .md file")
            return False
        path.unlink(missing_ok=True)
        return True

    def _audio_folders(self) -> list[Path]:
        """Direct subfolders of the meetings folder, never through a symlink."""
        root = self.folder.resolve()
        try:
            entries = list(self.folder.iterdir())
        except OSError:
            return []
        return [p for p in entries if not p.is_symlink() and p.is_dir() and p.resolve().parent == root]

    @staticmethod
    def _remove_wavs(folder: Path, older_than: float | None = None) -> int:
        """Remove ``*.wav`` files in ``folder`` (only those modified before ``older_than``), then the folder if
        it is empty. Never a whole tree. Returns how many files went."""
        removed = 0
        for wav in folder.glob("*.wav"):
            try:
                if wav.is_symlink() or not wav.is_file():
                    continue
                if older_than is not None and wav.stat().st_mtime >= older_than:
                    continue
                wav.unlink()
                removed += 1
            except OSError as exc:
                log.warning("A meeting audio file couldn't be removed (%s)", type(exc).__name__)
        try:
            folder.rmdir()  # only when empty
        except OSError:
            pass
        return removed
