# Accent check: fix-ups and vocabulary words to suggest, and adding them after a yes.
# Part of arvex/accent.py (#1728).

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .accent_models import Result
from .accent_score import MIN_REPEATS, align, normalise
from .stt import DEFAULT_VOCABULARY

# ---------------------------------------------------------------- suggestions

@dataclass
class Suggestions:
    fixups: list[tuple[str, str]] = field(default_factory=list)  # (heard, meant)
    vocabulary: list[str] = field(default_factory=list)
    mishears: list[tuple[str, str, int]] = field(default_factory=list)  # (heard, meant, times), never auto-fixed


def _names(expected: str) -> dict[str, str]:
    """Names and rare words in a line: capitalised mid-line, or all capitals. {normalised: as written}."""
    names = {}
    for i, raw in enumerate(expected.split()):
        word = raw.strip(".,!?;:\"'()")
        if len(word) >= 2 and word[0].isupper() and (i > 0 or word.isupper()):
            tokens = normalise(word)
            if len(tokens) == 1:
                names[tokens[0]] = word
    return names


def suggest(results: list[Result], vocabulary: list[str], fixups: dict[str, str]) -> Suggestions:
    """Fix-ups and vocabulary from the with-vocabulary pass.

    fixups.txt is applied to every transcript, so only a name or rare word is ever fixed that way,
    and only if the wrong word is not a word Dilshan really says in the lines. Mishears of common
    words (fox -> fur) are only reported.
    """
    known_vocab = {w.lower() for w in vocabulary} | {w.lower() for w in DEFAULT_VOCABULARY}
    said = {w for r in results for w in normalise(r.expected)}
    fix: Counter[tuple[str, str]] = Counter()
    plain: Counter[tuple[str, str]] = Counter()
    missed: dict[str, str] = {}
    for result in results:
        names = _names(result.expected)
        pairs = align(normalise(result.expected), normalise(result.heard))
        for i, (ref, hyp) in enumerate(pairs):
            if ref is None or hyp == ref:
                continue
            if ref in names:
                missed.setdefault(ref, names[ref])
                if hyp is not None:
                    fix[(_heard_words(pairs, i), names[ref])] += 1
            elif hyp is not None:
                plain[(hyp, ref)] += 1
    out = Suggestions()
    have = {k.lower() for k in fixups}
    for (heard, meant), n in sorted(fix.items()):
        if n >= MIN_REPEATS and heard not in said and heard not in have:
            out.fixups.append((heard, meant))
    out.vocabulary = sorted((w for w in missed.values() if w.lower() not in known_vocab), key=str.lower)
    out.mishears = [(h, m, n) for (h, m), n in plain.most_common()]
    return out


def _heard_words(pairs: list[tuple[str | None, str | None]], i: int) -> str:
    """What was heard for the word at `i`, with the extra words next to it ("our vex" for ARVEX)."""
    heard = [pairs[i][1] or ""]
    j = i - 1
    while j >= 0 and pairs[j][0] is None:
        heard.insert(0, pairs[j][1] or "")
        j -= 1
    j = i + 1
    while j < len(pairs) and pairs[j][0] is None:
        heard.append(pairs[j][1] or "")
        j += 1
    return " ".join(heard)


def _lines_in(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []


def new_suggestions(suggestions: Suggestions, data: Path) -> tuple[list[str], list[str]]:
    """The fix-up lines and vocabulary words that are not in the files yet."""
    have_fix = {line.partition("=>")[0].strip().lower() for line in _lines_in(data / "fixups.txt")}
    have_words = {line.strip().lower() for line in _lines_in(data / "vocabulary.txt")} | {
        w.lower() for w in DEFAULT_VOCABULARY}
    new_fix = [f"{heard} => {meant}" for heard, meant in suggestions.fixups if heard.lower() not in have_fix]
    return new_fix, [w for w in suggestions.vocabulary if w.lower() not in have_words]


def apply(suggestions: Suggestions, data: Path, ask: Callable[[str], str] = input,
          say: Callable[[str], None] = print) -> list[str]:
    """Show the new lines, ask y/N once, and append only the ones not already there. Returns what was added."""
    fix_file, vocab_file = data / "fixups.txt", data / "vocabulary.txt"
    new_fix, new_words = new_suggestions(suggestions, data)
    if not new_fix and not new_words:
        say("Nothing new to add.")
        return []
    for line in new_fix:
        say(f"  fixups.txt:     {line}")
    for word in new_words:
        say(f"  vocabulary.txt: {word}")
    if ask("Add these? [y/N] ").strip().lower() not in ("y", "yes"):
        say("Nothing was changed.")
        return []
    data.mkdir(parents=True, exist_ok=True)
    for path, lines in ((fix_file, new_fix), (vocab_file, new_words)):
        if lines:
            existing = path.read_text(encoding="utf-8") if path.is_file() else ""
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(("\n" if existing and not existing.endswith("\n") else "") + "\n".join(lines) + "\n")
    say("Added. To undo, delete those lines from the files in your data folder.")
    return new_fix + new_words
