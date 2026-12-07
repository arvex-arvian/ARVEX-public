# Small text helpers the spoken commands share (part of arvex/commands.py, #1728).

from __future__ import annotations

import re

_QUESTION_STARTS = ("why", "what", "how", "when", "who", "which", "where", "is ", "are ", "does ", "did ")
_MAX_WORDS = 10  # a longer sentence is a question for Claude, not a command


def _has(text: str, word: str) -> bool:
    return re.search(rf"\b{re.escape(word)}\b", text) is not None


def _plain(text: str) -> str:
    """Lower case, no punctuation, no wake word or polite filler, so whole-sentence patterns can match."""
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"\bplease\b", " ", t)
    # Only at the ends, so "can you sleep" or "do you rest" keep the words that make them questions.
    t = re.sub(r"^\s*(?:(?:hey|hi|ok|okay|arvex|arvix|arvis)\s+)+", " ", t + " ")
    t = re.sub(r"(?:\s+(?:now|for now|for a while|arvex|arvix|arvis))+\s*$", " ", " " + t)
    return " ".join(t.split())
