"""Text helpers: cleaning model output for speech and splitting a stream into sentences."""

from __future__ import annotations

import re

_MARKDOWN_PATTERNS = [
    (re.compile(r"```.*?```", re.DOTALL), " "),  # code blocks are not speakable
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"(\*\*|__)(.+?)\1"), r"\2"),
    (re.compile(r"(?<!\w)[*_](.+?)[*_](?!\w)"), r"\1"),
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE), ""),
    (re.compile(r"^\s*[-*+]\s+", re.MULTILINE), ""),
    (re.compile(r"^\s*>\s?", re.MULTILINE), ""),
]

SINHALA = range(0x0D80, 0x0E00)  # the Sinhala Unicode block


def has_sinhala(text: str) -> bool:
    return any(ord(char) in SINHALA for char in text)


def is_sinhala(text: str) -> bool:
    """True when most of the letters in `text` are Sinhala script (#70); False when it has no letters at all.

    Counts Sinhala code points, not `isalpha()`, because Sinhala vowel signs are marks, not letters.
    Joiners such as U+200D are neither, so they don't count.
    """
    sinhala = other = 0
    for char in text:
        if ord(char) in SINHALA:
            sinhala += 1
        elif char.isalpha():
            other += 1
    return sinhala > other


def squash(text: str) -> str:
    """Case-folded text with every run of whitespace as one space, for "did the user say this?" checks."""
    return " ".join(text.casefold().split())


def clean_for_speech(text: str) -> str:
    """Strip markdown and collapse whitespace so the TTS voice reads naturally."""
    for pattern, repl in _MARKDOWN_PATTERNS:
        text = pattern.sub(repl, text)
    return re.sub(r"\s+", " ", text).strip()


# A sentence ends with . ! ? (optionally followed by quotes/brackets) then whitespace.
# Avoid splitting on common abbreviations and decimal numbers.
_ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "st", "vs", "etc", "e.g", "i.e", "approx", "no"}
_BOUNDARY = re.compile(r"[.!?]+[\"')\]]*\s+")
_CLAUSE = re.compile(r"[,;:]\s+|\s[-\u2013\u2014]\s")  # a comma, semicolon, colon or dash between words


class SentenceChunker:
    """Accumulates streamed text and yields complete sentences as soon as they are ready.

    Short fragments are merged with the following sentence so the voice does not
    sound choppy ("Right." + "Here is the plan." are spoken together).
    """

    def __init__(self, min_chars: int = 20, first_clause_words: int = 0) -> None:
        self._buffer = ""
        self._min_chars = min_chars
        # So the voice can start sooner, the very first chunk may end at a clause once it has this many words.
        self._first_clause_words = first_clause_words
        self._started = False

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        out: list[str] = []
        if not self._started and self._first_clause_words:
            clause = self._first_clause()
            if clause:
                out.append(clause)
        start = 0
        pending = ""
        for match in _BOUNDARY.finditer(self._buffer):
            candidate = self._buffer[start:match.end()]
            if _ends_with_abbreviation(candidate):
                continue
            if pending and is_sinhala(pending) != is_sinhala(candidate):
                out.append(pending.strip())  # a short sentence isn't merged across languages: each keeps its voice
                pending = ""
            pending += candidate
            start = match.end()
            if len(pending.strip()) >= self._min_chars:
                out.append(pending.strip())
                pending = ""
        self._buffer = pending + self._buffer[start:]
        if out:
            self._started = True
        return out

    def _first_clause(self) -> str:
        if has_sinhala(self._buffer):  # a clause could mix English and Sinhala: wait for whole sentences
            return ""
        sentence = _BOUNDARY.search(self._buffer)
        for match in _CLAUSE.finditer(self._buffer):
            first_sentence = self._buffer[:sentence.end()].strip() if sentence else ""
            if sentence and sentence.start() < match.start() and len(first_sentence) >= self._min_chars:
                return ""  # a long enough sentence comes first; the normal rules send it
            head = self._buffer[:match.start() + 1].strip()
            if len(head.split()) >= self._first_clause_words:
                self._buffer = self._buffer[match.end():]
                return head
        return ""

    def flush(self) -> list[str]:
        rest = self._buffer.strip()
        self._buffer = ""
        if not rest:
            return []
        return _split_by_script(rest) if has_sinhala(rest) else [rest]


def _split_by_script(text: str) -> list[str]:
    """`text` cut at the sentence ends where it changes between Sinhala and any other script."""
    parts: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(text):
        parts.append(text[start:match.end()])
        start = match.end()
    parts.append(text[start:])
    out: list[str] = []
    for part in filter(str.strip, parts):
        if out and is_sinhala(out[-1]) == is_sinhala(part):
            out[-1] += part
        else:
            out.append(part)
    return [part.strip() for part in out]


def _ends_with_abbreviation(chunk: str) -> bool:
    stripped = chunk.rstrip()
    if not stripped.endswith("."):
        return False
    words = stripped[:-1].split()
    if not words:
        return False
    last = words[-1].lower().strip("(\"'")
    if last in _ABBREVIATIONS:
        return True
    # Single capital letters such as initials ("J. R. R. Tolkien")
    return len(last) == 1 and last.isalpha()


class CodeFenceFilter:
    """Drop ``` fenced code blocks from streamed text, so code is never read aloud.

    Run it before `SentenceChunker`: the chunker would otherwise split inside a block.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self.inside = False

    def feed(self, text: str) -> str:
        self._buffer += text
        out: list[str] = []
        while True:
            index = self._buffer.find("```")
            if index < 0:
                # Hold back up to two trailing backticks: they may be the start of a fence.
                held = min(len(self._buffer) - len(self._buffer.rstrip("`")), 2)
                cut = len(self._buffer) - held
                if not self.inside:
                    out.append(self._buffer[:cut])
                self._buffer = self._buffer[cut:]
                return "".join(out)
            if not self.inside:
                out.append(self._buffer[:index])
            self._buffer = self._buffer[index + 3:]
            self.inside = not self.inside

    def flush(self) -> str:
        rest, self._buffer = self._buffer, ""
        inside, self.inside = self.inside, False
        return "" if inside else rest
