"""Where a raw-clips edit cuts (#2083): pure code, no files, no ffmpeg.

The input is each clip's words as Whisper heard them, each a single token that may still carry its punctuation
("there."). A kept stretch is a run of non-filler words whose gaps are `MAX_GAP` or less; a filler or a longer
silence ends it. Padding is the Sunday cut's (`cut_make.cut_points`): 0.15 s before, 0.25 s after, never into the
neighbouring word (a filler counts as one), on the 1/30 s grid. So a cut never lands inside a word.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .cut_make import cut_points
from .cut_model import TAIL_PAD
from .edit_model import MAX_SECONDS
from .words import Word, script_words

FILLERS = frozenset({"um", "umm", "uh", "uhh", "erm"})
MAX_GAP = 0.6  # seconds of silence kept inside a stretch; a longer one is cut
MAX_PIECES = 150  # one ffmpeg input each: keeps the render's command line well under Windows' 32k characters
_LETTERS = re.compile(r"[^a-z']")
_SENTENCE_END = (".", "?", "!")


@dataclass(frozen=True)
class Piece:
    """One kept stretch: clip number (0-based), its start and end in that clip, and the words spoken in it."""

    clip: int
    start: float
    end: float
    words: tuple[Word, ...]

    @property
    def seconds(self) -> float:
        return self.end - self.start


def is_filler(word: Word) -> bool:
    return _LETTERS.sub("", word.word.lower()) in FILLERS


def keep_spans(words: list[Word], length: float, clip: int = 0) -> list[Piece]:
    """Every stretch of one clip to keep, in order. [] when there is no speech. `length` is the clip's length."""
    runs: list[tuple[int, int]] = []
    for i, w in enumerate(words):
        if is_filler(w):
            continue
        if runs and runs[-1][1] == i - 1 and w.start - words[i - 1].end <= MAX_GAP:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    pieces: list[Piece] = []
    for first, last in runs:
        start, end = cut_points(words, first, last)
        start, end = max(0.0, start), min(end, length) if length > 0 else end
        spoken = tuple(words[first:last + 1])
        if pieces and start < pieces[-1].end:  # pads that overlap: one stretch
            pieces[-1] = Piece(clip, pieces[-1].start, max(pieces[-1].end, end), pieces[-1].words + spoken)
        elif end > start:
            pieces.append(Piece(clip, start, end, spoken))
    return pieces


def trim_to(pieces: list[Piece], limit: float = MAX_SECONDS, max_pieces: int = MAX_PIECES) -> list[Piece]:
    """`pieces` cut to at most `limit` seconds of output and `max_pieces` pieces: after the last word that ends a
    sentence (.?!) inside both limits, or after the last whole word that fits when no sentence ends in time. []
    when not even one word fits."""
    if sum(p.seconds for p in pieces) <= limit and len(pieces) <= max_pieces:
        return pieces
    fits: tuple[int, int, float] | None = None  # (piece, words kept, new end)
    sentence: tuple[int, int, float] | None = None
    before = 0.0
    for k, p in enumerate(pieces[:max_pieces]):
        for n, w in enumerate(p.words):
            nxt = p.words[n + 1].start if n + 1 < len(p.words) else p.end
            stop = max(w.end, min(p.end, w.end + TAIL_PAD, nxt))
            if before + stop - p.start > limit:
                break
            fits = (k, n + 1, stop)
            if w.word.endswith(_SENTENCE_END):
                sentence = fits
        before += p.seconds
        if before > limit:
            break
    chosen = sentence or fits
    if chosen is None:
        return []
    k, n, stop = chosen
    last = pieces[k]
    return [*pieces[:k], Piece(last.clip, last.start, round(stop, 3), last.words[:n])]


def rebase(pieces: list[Piece]) -> list[Word]:
    """The kept words on the output timeline (the pieces back to back), without their punctuation, as `words.json`
    and the captions want them."""
    out: list[Word] = []
    offset = 0.0
    for p in pieces:
        for w in p.words:
            if text := " ".join(script_words(w.word)):
                out.append(Word(text, round(max(0.0, offset + w.start - p.start), 3),
                                round(min(offset + p.seconds, offset + w.end - p.start), 3)))
        offset += p.seconds
    return out


def sentences(pieces: list[Piece]) -> list[str]:
    """The kept words as sentences with their punctuation: `script.json`'s spoken lines."""
    out: list[str] = []
    current: list[str] = []
    for w in (w for p in pieces for w in p.words if script_words(w.word)):
        current.append(w.word)
        if w.word.endswith(_SENTENCE_END):
            out.append(" ".join(current))
            current = []
    return [*out, " ".join(current)] if current else out
