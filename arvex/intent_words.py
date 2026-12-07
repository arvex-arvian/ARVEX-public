# Command router words: normalising, the command-word gate and its vocabulary, and examples made ready.
# Part of arvex/intent.py (#1728).

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from .commands import is_stop_command
from .intent_base import (
    _EXTRA_FILLERS,
    _FIRST_PERSON,
    _NOT_COMMAND_WORDS,
    _QUESTION_STARTS,
    _SLOT,
    _SYNONYMS,
    _WEAK_WORDS,
    BUILTIN_TARGETS,
    MAX_WORDS,
    Target,
)
from .skills import strip_fillers

# ------------------------------------------------------------------ the words


def _word(w: str) -> str:
    """One word made singular and mapped to its command word."""
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("s") and len(w) > 3 and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    return _SYNONYMS.get(w, w)


def _light(text: str) -> list[str]:
    """Lower case, no punctuation or fillers: the words a slot value is taken from."""
    return strip_fillers(text.replace("'", "").replace("’", ""), _EXTRA_FILLERS).split()


def normalise(text: str) -> str:
    """`text` as the router compares it: no fillers, singular, command-word mishears fixed."""
    return " ".join(_word(w) for w in _light(text))


def looks_like_command(text: str, strong: bool = False) -> bool:
    """Short, has a command word, and isn't a question, something about the speaker or "stop talking".
    `strong`: the command word must be more than an everyday verb, as the Haiku pass needs."""
    raw = re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split()
    raw = [w for w in raw if w not in ("hey", "ok", "okay", "arvex", "arvix", "arvis", "so", "um", "uh")]
    if not raw or len(raw) > MAX_WORDS or raw[0] in _QUESTION_STARTS or raw[0] in _FIRST_PERSON:
        return False
    plain = normalise(text)
    # "Stop it" or "ok stop it now" asks ARVEX to stop talking, never for the kill switch.
    if is_stop_command(text) or is_stop_command(plain):
        return False
    found = set(plain.split()) & _command_words()
    return bool(found - _WEAK_WORDS if strong else found)


_vocabulary: frozenset[str] | None = None


def _command_words() -> frozenset[str]:
    """The words of the built-in examples and the skills' targets seen so far, without the glue words."""
    global _vocabulary
    if _vocabulary is None:
        _vocabulary = _words_of(BUILTIN_TARGETS)
    return _vocabulary


def _words_of(targets: Any) -> frozenset[str]:
    """The command words of `targets`' examples. Each example is prepared for scoring on the way."""
    return frozenset({w for t in targets for e in t.examples for w in _prepared(e)[1]} - _NOT_COMMAND_WORDS)


def learn_words(targets: list[Target]) -> None:
    """Add the command words of `targets` (the skills' ones) to the gate's vocabulary."""
    global _vocabulary
    _vocabulary = _command_words() | _words_of(targets)


@lru_cache(maxsize=1024)
def _prepared(example: str) -> tuple[str, tuple[str, ...], str]:
    """(slot name or "", the example's own words normalised, those words as one string), worked out once."""
    found = _SLOT.search(example)
    if found is None:
        own = tuple(normalise(example).split())
        return "", own, " ".join(own)
    own = tuple(normalise(example[:found.start()]).split() + normalise(example[found.end():]).split())
    return found.group(1), own, " ".join(own)
