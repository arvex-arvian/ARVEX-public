"""Whisper's word lists: the vocabulary, the mishear fix-ups and the files they live in. Moved from stt.py (#1729)."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Literal, NamedTuple

log = logging.getLogger("arvex.stt")  # one logger name for speech to text, as before

# Names Whisper should expect. Your own words go in data/vocabulary.txt, one per line.
DEFAULT_VOCABULARY = ("ARVEX", "Arvian", "Dilshan", "Melbourne", "Hisense")
MAX_PROMPT_CHARS = 400  # Whisper's prompt is short; a long one also slows every decode


def load_vocabulary(path: Path | None) -> list[str]:
    """The built-in names plus the words in `path` (one per line, # for comments), without repeats."""
    words = list(DEFAULT_VOCABULARY)
    for line in _lines(path):
        if line.lower() not in (w.lower() for w in words):
            words.append(line)
    return words


def load_fixups(path: Path | None) -> dict[str, str]:
    """Repeat mishears from `path`, one per line as `heard => meant` (for example `acex => ARVEX`)."""
    fixups = {}
    for line in _lines(path):
        heard, sep, meant = line.partition("=>")
        if sep and heard.strip() and meant.strip():
            fixups[heard.strip().lower()] = meant.strip()
    return fixups


def apply_fixups(text: str, fixups: dict[str, str]) -> str:
    for heard, meant in fixups.items():
        # A function, not a template: "C\#" or "\1" in fixups.txt is plain text, never a regex error.
        text = re.sub(rf"(?<!\w){re.escape(heard)}(?!\w)", lambda _m, meant=meant: meant, text, flags=re.IGNORECASE)
    return text


def _lines(path: Path | None) -> list[str]:
    if path is None or not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("Couldn't read %s (%s); ignoring it.", path.name, exc)
        return []
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def _write_lines(path: Path, lines: list[str]) -> None:
    """Replace `path` in one step (a temp file, then os.replace), so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    os.replace(tmp, path)


def _raw_lines(path: Path) -> list[str]:
    """Every line of `path` (comments and blanks included), or none if it doesn't exist yet."""
    if not path.is_file():
        return []
    return path.read_text(encoding="utf-8").splitlines()


def add_word(path: Path, word: str) -> bool:
    """Append `word` to the vocabulary file. False, writing nothing, if it is already known (any case)."""
    if word.lower() in (w.lower() for w in load_vocabulary(path)):
        return False
    _write_lines(path, [*_raw_lines(path), word])
    return True


def remove_word(path: Path, word: str) -> Literal["removed", "missing", "builtin"]:
    """Remove `word` from the vocabulary file; comments and other lines stay as they are."""
    key = word.lower()
    if key in (w.lower() for w in DEFAULT_VOCABULARY):
        return "builtin"
    lines = _raw_lines(path)
    kept = [line for line in lines if line.strip().startswith("#") or line.strip().lower() != key]
    if len(kept) == len(lines):
        return "missing"
    _write_lines(path, kept)
    return "removed"


def set_fixup(path: Path, heard: str, meant: str) -> bool:
    """Write `heard => meant`, replacing an earlier line for the same `heard`. True if it replaced one."""
    key = heard.strip().lower()
    new = f"{heard.strip()} => {meant.strip()}"
    out: list[str] = []
    replaced = False
    for line in _raw_lines(path):
        before, sep, after = line.partition("=>")
        if sep and not line.strip().startswith("#") and before.strip().lower() == key and after.strip():
            if not replaced:
                out.append(new)
            replaced = True
            continue
        out.append(line)
    if not replaced:
        out.append(new)
    _write_lines(path, out)
    return replaced


class _Words(NamedTuple):
    """What one decode uses, swapped in whole so a running decode never sees a half-edited list."""

    vocabulary: tuple[str, ...]
    hotwords: str | None  # the comma list, capped at MAX_PROMPT_CHARS; the prompt is this plus a full stop
    fixups: dict[str, str]


def _build_words(vocabulary, fixups) -> _Words:
    """Built-in names first, then your words newest first, so the newest still fit when the list is long."""
    words = list(vocabulary)
    builtin = {w.lower() for w in DEFAULT_VOCABULARY}
    ordered = [w for w in words if w.lower() in builtin] + [w for w in reversed(words) if w.lower() not in builtin]
    listed = ""
    for word in ordered:  # whole words only, never cut mid-word
        longer = f"{listed}, {word}" if listed else word
        if len(longer) + 1 > MAX_PROMPT_CHARS:
            break
        listed = longer
    return _Words(tuple(words), listed or None, dict(fixups or {}))


PROMPT_ECHO_MIN_WORDS = 3  # "Arvex, Dilshan" can be meant; three or more prompt words and nothing else is Whisper


def _only_prompt_words(text: str, vocabulary) -> bool:
    """True when `text` is nothing but the prompt's own words, which Whisper reads back on silence or echo."""
    known = {w for entry in vocabulary for w in re.findall(r"[\w']+", entry.lower())}
    said = re.findall(r"[\w']+", text.lower())
    return len(said) >= PROMPT_ECHO_MIN_WORDS and all(w in known for w in said)


def reload_words(data: Path, transcriber) -> bool:
    """Read the word files in `data` again and give them to a running transcriber, so the next decode uses them.

    False when the transcriber can't take new words (a fake, or none): they apply at the next start.
    """
    set_words = getattr(transcriber, "set_words", None)
    if set_words is None:
        return False
    set_words(load_vocabulary(data / "vocabulary.txt"), load_fixups(data / "fixups.txt"))
    return True
