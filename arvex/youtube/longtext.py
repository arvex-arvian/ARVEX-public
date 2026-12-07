"""A long video's text (#1114): the description with its chapters, the chapter check and the captions.

Moved out of `longedit.py` (#1769), which re-exports every name here so `from arvex.youtube.longedit import X`
keeps working. Chapter times are the chapter's start floored to a whole second, the first at `0:00`.
"""

from __future__ import annotations

from .longscript import chapters_of
from .longvoice import Timeline
from .words import Word

CAPTION_CHARS = 42
CAPTION_SECONDS = 4.0  # a caption line stays up at most this long
CAPTION_GAP = 0.45  # a pause this long between two words starts a new line
MIN_CAPTION = 0.3
AI_LINE = "Made with AI tools."
SOURCES_LISTED = 40
DESCRIPTION_MAX = 5000  # YouTube's limit


def stamp(seconds: float) -> str:
    """A chapter time for the description: M:SS, floored to the whole second."""
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def make_description(script: dict, timeline: Timeline) -> str:
    """The description: the title, the chapters (the first at 0:00), the sources and the AI line."""
    title = " ".join(str(script.get("title") or "").split())
    lines = [title, "", "Chapters"]
    for chapter in timeline.chapters:
        label = " ".join(chapter.title.split()) or chapter.kind
        lines.append(f"{stamp(chapter.start)} {label}")
    seen: set[str] = set()
    sources: list[str] = []
    for chapter in chapters_of(script):
        for fact in chapter.get("facts", []):
            if isinstance(fact, dict) and isinstance(fact.get("url"), str) and fact["url"] not in seen:
                seen.add(fact["url"])
                claim = " ".join(str(fact.get("claim") or "").split())[:80]
                sources.append(f"- {claim}: {fact['url']}" if claim else f"- {fact['url']}")
    if sources:
        lines += ["", "Sources", *sources[:SOURCES_LISTED]]
    lines += ["", AI_LINE]
    return "\n".join(lines)[:DESCRIPTION_MAX] + "\n"


def chapter_lines(description: str) -> list[str]:
    """The lines of the "Chapters" block: after the "Chapters" heading, up to the next blank line. The title and
    the sources are never read as chapters, so a title such as "9:00 to 5:00 ..." doesn't count."""
    lines = description.splitlines()
    try:
        start = lines.index("Chapters") + 1
    except ValueError:
        return []
    out = []
    for line in lines[start:]:
        if not line.strip():
            break
        out.append(line)
    return out


def chapter_problems(description: str) -> list[str]:
    """What is wrong with the chapters in a description, by YouTube's rules: the first at 0:00, at least 10 s apart."""
    stamps = []
    for line in chapter_lines(description):
        head, _, rest = line.partition(" ")
        minutes, _, secs = head.partition(":")
        if rest and minutes.isdigit() and secs.isdigit() and len(secs) == 2:
            stamps.append(int(minutes) * 60 + int(secs))
    found = []
    if not stamps or stamps[0] != 0:
        found.append("the first chapter isn't at 0:00")
    if any(b - a < 10 for a, b in zip(stamps, stamps[1:], strict=False)):
        found.append("a chapter is shorter than 10 seconds")
    return found


def _srt_time(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def make_srt(words: list[Word]) -> str:
    """Captions, one line each of 42 characters or fewer, from the voice's word times."""
    cues: list[tuple[float, float, str]] = []
    line: list[Word] = []

    def flush() -> None:
        if line:
            cues.append((line[0].start, line[-1].end, " ".join(w.word for w in line)))
            line.clear()

    for word in words:
        text = word.word[:CAPTION_CHARS]
        if line:
            joined = len(" ".join(w.word for w in line)) + 1 + len(text)
            if (joined > CAPTION_CHARS or word.start - line[-1].end >= CAPTION_GAP
                    or word.end - line[0].start > CAPTION_SECONDS):
                flush()
        line.append(Word(text, word.start, word.end))
    flush()
    out = []
    for i, (start, end, text) in enumerate(cues):
        end = max(end, start + MIN_CAPTION)
        if i + 1 < len(cues):
            end = min(end, max(cues[i + 1][0], start + 0.05))
        out.append(f"{i + 1}\n{_srt_time(start)} --> {_srt_time(end)}\n{text}\n")
    return "\n".join(out)
