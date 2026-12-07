"""Word timings for a Short's voiceover (#843): `words.json` v1, which the captions step reads.

`align()` puts the script's own words onto whatever timed words came back (Edge word boundaries or Whisper), so
"2026" spoken as "twenty twenty-six" or a misheard word still gets a time. Gaps are filled by splitting the free
time by word length, and times never go backwards.
"""

from __future__ import annotations

import json
import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import NamedTuple

WORDS_JSON = "words.json"
VERSION = 1
_EDGE_PUNCT = re.compile(r"^[^\w]+|[^\w]+$")


class Word(NamedTuple):
    word: str
    start: float
    end: float


def script_words(text: str) -> list[str]:
    """The script's words in order, punctuation stripped from the ends ("tables." -> "tables")."""
    out = []
    for token in text.split():
        word = _EDGE_PUNCT.sub("", token)
        if word:
            out.append(word)
    return out


def _norm(word: str) -> str:
    return re.sub(r"[^\w]", "", word.lower())


def _spread(words: list[str], start: float, end: float) -> list[tuple[float, float]]:
    """Split `start`..`end` between `words` by their length."""
    if not words:
        return []
    weights = [max(1, len(w)) for w in words]
    total = sum(weights)
    span = max(0.0, end - start)
    out, t = [], start
    for w in weights:
        nxt = t + span * w / total
        out.append((t, nxt))
        t = nxt
    return out


def align(words: list[str], timed: list[Word], start: float, end: float) -> list[Word]:
    """`words` with times inside `start`..`end`. `timed` holds times relative to `start` (may be empty)."""
    times: list[tuple[float, float] | None] = [None] * len(words)
    if timed:
        matcher = SequenceMatcher(None, [_norm(w) for w in words], [_norm(t.word) for t in timed], autojunk=False)
        for a, b, n in matcher.get_matching_blocks():
            for k in range(n):
                t = timed[b + k]
                times[a + k] = (start + t.start, start + t.end)
    i = 0
    while i < len(words):
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < len(words) and times[j] is None:
            j += 1
        lo = times[i - 1][1] if i > 0 and times[i - 1] is not None else start
        hi = times[j][0] if j < len(words) and times[j] is not None else end
        for k, span in enumerate(_spread(words[i:j], lo, max(lo, hi)), i):
            times[k] = span
        i = j
    out, last = [], start
    for word, (s, e) in zip(words, times, strict=True):
        s = min(max(s, last), end)
        e = min(max(e, s), end)
        out.append(Word(word, s, e))
        last = e
    return out


def to_json(short_id: str, voice: str, timing: str, seconds: float, rate: int, normalised: bool,
            words: list[Word], speakers: list[str] | None = None, voices: dict[str, str] | None = None) -> dict:
    """`words.json` v1. A two-voice dialogue (#1108) adds, without changing the version: `speaker` on each word
    (`speakers` holds one name per word) and a top-level `speakers` map of speaker name to Edge voice id."""
    out = {"version": VERSION, "short_id": short_id, "voice": voice, "timing": timing,
           "seconds": round(seconds, 3), "sample_rate": rate, "normalised": normalised,
           "words": [{"word": w.word, "start": round(w.start, 3), "end": round(w.end, 3)} for w in words]}
    if speakers is not None:
        for entry, speaker in zip(out["words"], speakers, strict=True):
            entry["speaker"] = speaker
        out["speakers"] = dict(voices or {})
    return out


def write_words(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_words(path: Path) -> list[Word]:
    """The words of a `words.json`. ValueError if it isn't version 1 in the agreed shape."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("words"), list):
        raise ValueError("not a words.json v1")
    try:
        return [Word(str(w["word"]), float(w["start"]), float(w["end"])) for w in data["words"]]
    except (KeyError, TypeError, ValueError):
        raise ValueError("a word without word, start and end") from None
