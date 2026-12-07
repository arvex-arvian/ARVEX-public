"""Finding the week's long video and its sentences for a Sunday cut (#1115), moved out of `cut.py` (#1766).

`data/youtube/nova/long/<date>-<slug>/` is read only: `long.mp4`, `words.json` v1, `timeline.json` v1 with each
chapter's `text`, `start` and `end`, and `script.json` facts. Nothing is ever written into that folder.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from .cut_model import _SENTENCE_END, LONG_WINDOW_DAYS, Chapter, CutError, LongSource, Sentence, _read_json
from .plan import ShortFolder
from .review import LONG_ID
from .words import WORDS_JSON, read_words, script_words


def _load(path: Path) -> LongSource:
    """The long video's files. Raises CutError when one is missing or isn't in the agreed shape."""
    try:
        words = read_words(path / WORDS_JSON)
    except (OSError, ValueError):
        raise CutError("The long video has no usable word timings.") from None
    timeline = _read_json(path / "timeline.json")
    raw = timeline.get("chapters") if isinstance(timeline, dict) and timeline.get("version") == 1 else None
    if not isinstance(raw, list) or not raw:
        raise CutError("The long video has no usable chapters.")
    chapters = []
    for i, c in enumerate(raw):
        text = c.get("text") if isinstance(c, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise CutError("The long video has no usable chapters.")
        title = c.get("title")
        chapters.append(Chapter(i, " ".join(title.split())[:80] if isinstance(title, str) else "", text))
    script = _read_json(path / "script.json")
    facts = script.get("facts") if isinstance(script, dict) else None
    return LongSource(path, path.name, words, chapters,
                      [f for f in facts if isinstance(f, dict)] if isinstance(facts, list) else [])


def this_weeks_long(root: Path, today: date) -> LongSource | None:
    """The newest long video under `root` dated in the last 7 days that has its `long.mp4`, or None. Raises
    CutError when it is there but its word timings or chapters are missing or broken."""
    try:
        folders = sorted((p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and LONG_ID.fullmatch(p.name)),
                         key=lambda p: p.name, reverse=True)
    except OSError:
        return None
    for folder in folders:
        try:
            made = date.fromisoformat(folder.name[:10])
        except ValueError:
            continue
        if 0 <= (today - made).days < LONG_WINDOW_DAYS and (folder / "long.mp4").is_file():
            return _load(folder)
    return None


def already_cut(shorts_root: Path, long_id: str) -> ShortFolder | None:
    """The newest Short folder cut from the long video `long_id`, or None."""
    try:
        folders = sorted((p for p in shorts_root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    except OSError:
        return None
    for folder in folders:
        data = _read_json(folder / "script.json")
        cut_from = data.get("cut_from") if isinstance(data, dict) and data.get("kind") == "cut" else None
        if isinstance(cut_from, dict) and cut_from.get("id") == long_id:
            return ShortFolder(folder)
    return None


def sentences(src: LongSource) -> list[Sentence]:
    """The chapters' sentences with the words they cover. Raises CutError when the chapter texts and `words.json`
    don't hold the same words in the same order (the long video's contract)."""
    found: list[Sentence] = []
    at = 0
    for chapter in src.chapters:
        for text in _SENTENCE_END.split(" ".join(chapter.text.split())):
            n = len(script_words(text))
            if n == 0:
                continue
            found.append(Sentence(len(found) + 1, chapter.index, text, at, at + n - 1, 0.0, 0.0))
            at += n
    if at != len(src.words) or [w for s in found for w in script_words(s.text)] != [w.word for w in src.words]:
        raise CutError("The long video's words don't match its chapters.")
    return [Sentence(s.n, s.chapter, s.text, s.first_word, s.last_word, src.words[s.first_word].start,
                     src.words[s.last_word].end) for s in found]


def transcript(src: LongSource, sents: list[Sentence]) -> str:
    return "\n".join(f"[{s.n}] (chapter {s.chapter + 1}: {src.chapters[s.chapter].title}) {s.text} "
                     f"({s.end - s.start:.1f} s)" for s in sents)
