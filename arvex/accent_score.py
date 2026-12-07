# Accent check settings and scoring: normalise, align, word error rate and the one-mishear word pair.
# Part of arvex/accent.py (#1728).

from __future__ import annotations

import difflib
import re
from pathlib import Path

DEFAULT_MODELS = ("small.en", "medium.en", "large-v3-turbo")
FALLBACK_MODEL = "small.en"
MAX_SECONDS_PER_SENTENCE = 1.5  # #259: a reply has to start fast, so slower models can't be the default
TIE_POINTS = 1.0  # within this many WER points of the best, the faster model wins
MIN_REPEATS = 2  # a mishear has to happen this many times before it is suggested as a fix-up
WORST_LINES = 5
LINES_SOURCE = Path(__file__).resolve().parent.parent / "docs" / "accent-lines.txt"
FOLDER = "accent"
REPORT_MD, REPORT_JSON, SESSION_JSON = "report.md", "report.json", "session.json"
RECORD_TIMEOUT = 20.0  # seconds to wait for one line to be spoken


# ---------------------------------------------------------------- scoring

_CONTRACTIONS = {
    "i'm": "i am", "i've": "i have", "i'll": "i will", "i'd": "i would", "don't": "do not",
    "doesn't": "does not", "didn't": "did not", "isn't": "is not", "aren't": "are not",
    "wasn't": "was not", "can't": "can not", "won't": "will not", "it's": "it is",
    "that's": "that is", "what's": "what is", "there's": "there is", "here's": "here is",
    "you're": "you are", "you've": "you have", "you'll": "you will", "we're": "we are",
    "they're": "they are", "let's": "let us", "he's": "he is", "she's": "she is",
}
_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
          "sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMBERS = {word: str(n) for n, word in enumerate(_UNITS)}
_NUMBERS.update({word: str(20 + 10 * n) for n, word in enumerate(_TENS)})
_NUMBERS["hundred"] = "100"
_TENS_AS_DIGITS = {_NUMBERS[word] for word in _TENS}


def normalise(text: str) -> list[str]:
    """Words for scoring: lowercase, contractions expanded, numbers as digits, punctuation gone."""
    t = text.lower().replace("’", "'")
    t = re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", t)
    t = re.sub(r"\bo'clock\b", " ", t)
    t = re.sub(r"\b[a-z]+'[a-z]+\b", lambda m: _CONTRACTIONS.get(m.group(0), m.group(0)), t)
    t = re.sub(r"(?<=\d),(?=\d)", "", t)  # 1,000 -> 1000
    t = re.sub(r"[^a-z0-9\s]", " ", t.replace("-", " "))  # the clock's colon too: 7:30 -> 7 30
    words: list[str] = []
    for word in t.split():
        digits = _NUMBERS.get(word, word)
        if words and words[-1] in _TENS_AS_DIGITS and digits.isdigit() and 1 <= int(digits) <= 9 and word in _NUMBERS:
            words[-1] = str(int(words[-1]) + int(digits))  # twenty one -> 21
        else:
            words.append(digits)
    return words


def align(ref: list[str], hyp: list[str]) -> list[tuple[str | None, str | None]]:
    """Edit-distance alignment: (ref, hyp) pairs; None on the left is an insertion, on the right a deletion."""
    n, m = len(ref), len(hyp)
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        cost[i][0] = i
    for j in range(m + 1):
        cost[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost[i][j] = min(cost[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]), cost[i - 1][j] + 1, cost[i][j - 1] + 1)
    pairs: list[tuple[str | None, str | None]] = []
    i, j = n, m
    while i or j:
        if i and j and cost[i][j] == cost[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            pairs.append((ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif i and cost[i][j] == cost[i - 1][j] + 1:
            pairs.append((ref[i - 1], None))
            i -= 1
        else:
            pairs.append((None, hyp[j - 1]))
            j -= 1
    pairs.reverse()
    return pairs


def wer(pairs: list[tuple[str | None, str | None]]) -> tuple[int, int]:
    """(errors, reference words) of one alignment. Corpus WER is the sum of errors over the sum of words."""
    return sum(r != h for r, h in pairs), sum(r is not None for r, _ in pairs)


def score(expected: str, heard: str) -> tuple[int, int]:
    return wer(align(normalise(expected), normalise(heard)))


MAX_PAIR_WORDS = 3  # a fix-up longer than this is a rewritten sentence, not one mishear


def _as_spoken(words: list[str], raw: str) -> str:
    """`words` (normalised) with the casing the user used in `raw`: ARVEX stays ARVEX."""
    cased = {w.lower(): w for w in re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", raw)}
    return " ".join(cased.get(w, w) for w in words)


def _closest_window(heard: list[str], meant: list[str]) -> list[str]:
    """The run of heard words that looks most like a short `meant` (for "I said ARVEX" after a whole sentence)."""
    size = len(meant)
    wanted = " ".join(meant)
    windows = [heard[i:i + size] for i in range(len(heard) - size + 1)]
    best = max(windows, key=lambda w: difflib.SequenceMatcher(None, " ".join(w), wanted).ratio())
    return best if difflib.SequenceMatcher(None, " ".join(best), wanted).ratio() >= 0.5 else []


def word_pair(heard: str, meant: str) -> tuple[str, str] | None:
    """The one mishear in a correction as (heard, meant), such as ("acex", "ARVEX"); None if there isn't one.

    The sentences must differ in a single run of 1 to 3 words on each side, with the rest matching (a sentence
    of 3 words or fewer can be all one run). A meant side of 3 words or fewer that is shorter than the heard
    sentence ("I said ARVEX") is matched against the closest run of heard words. None for a heard word that
    is a number, 2 letters or fewer, or a common word, so no fix-up is ever offered that rewrites every sentence.
    """
    from .skills.vocabulary import COMMON_WORDS  # not at the top: skills import this module

    said, meant_words = normalise(heard), normalise(meant)
    if not said or not meant_words or said == meant_words:
        return None
    if len(meant_words) <= MAX_PAIR_WORDS and len(meant_words) < len(said):
        said_run = _closest_window(said, meant_words)
        meant_run = meant_words
        if not said_run or said_run == meant_run:
            return None
    else:
        pairs = align(meant_words, said)
        changed = [i for i, (r, h) in enumerate(pairs) if r != h]
        if changed != list(range(changed[0], changed[0] + len(changed))):
            return None  # more than one separate difference
        said_run = [h for r, h in pairs[changed[0]:changed[-1] + 1] if h is not None]
        meant_run = [r for r, h in pairs[changed[0]:changed[-1] + 1] if r is not None]
        if not said_run or not meant_run or max(len(said_run), len(meant_run)) > MAX_PAIR_WORDS:
            return None
        if len(changed) == len(pairs) and len(pairs) > MAX_PAIR_WORDS:
            return None  # nothing matched around it: a whole new sentence
    heard_text = " ".join(said_run)
    if len(heard_text) <= 2 or heard_text.isdigit() or all(w in COMMON_WORDS for w in said_run):
        return None
    return heard_text, _as_spoken(meant_run, meant)


def _percent(errors: int, words: int) -> float:
    return 100.0 * errors / words if words else 0.0
