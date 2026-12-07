"""Wake word detection on top of transcribed speech.

"ARVEX" is not a dictionary word, so speech-to-text hears it in many ways
("arvix", "our vex", "harvex"...). We fuzzy-match the first few words of each
short utterance against the wake word and any known mishearings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

# Common ways Whisper transcribes "ARVEX".
DEFAULT_ALIASES = (
    "arvex", "arvix", "arvax", "arveks", "arvecs", "arbex", "harvex", "ar vex",
    "our vex", "are vex", "or vex", "r vex", "arv x", "aravex", "avex",
)

_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
_GREETINGS = {"hey", "hi", "hello", "ok", "okay", "yo", "oi"}


@dataclass(frozen=True)
class WakeMatch:
    detected: bool
    command: str = ""  # anything said after the wake word, e.g. "what's the time"
    score: float = 0.0
    heard: str = ""  # the words that came closest to the wake word


class WakeWordMatcher:
    def __init__(self, wake_word: str = "arvex", threshold: float = 85.0) -> None:
        # Normalise like transcripts, so "Arvex!" still matches.
        self.wake_word = " ".join(_WORD.findall(wake_word.lower())) or wake_word.lower().strip()
        aliases = set(DEFAULT_ALIASES) if self.wake_word == "arvex" else set()
        aliases.add(self.wake_word)
        self.aliases = sorted(aliases)
        self.threshold = threshold

    def match(self, transcript: str, threshold: float | None = None) -> WakeMatch:
        """`threshold` overrides the usual one, e.g. a looser one while ARVEX is asleep."""
        words = _WORD.findall(transcript.lower())
        if not words:
            return WakeMatch(False)
        threshold = self.threshold if threshold is None else threshold

        # The wake word must come early: skip a leading greeting ("hey arvex").
        offset = 1 if words[0] in _GREETINGS and len(words) > 1 else 0
        best = WakeMatch(False)
        for start in range(offset, min(offset + 2, len(words))):
            for length in (1, 2):
                if start + length > len(words):
                    continue
                candidate = " ".join(words[start:start + length])
                score = max(fuzz.ratio(candidate, alias) for alias in self.aliases)
                if score > best.score:
                    command = _remainder(transcript, start + length)
                    best = WakeMatch(score >= threshold, command, score, candidate)
        return best

    def near_miss(self, transcript: str, floor: float, best: WakeMatch | None = None) -> bool:
        """Speech that misses the wake word but was probably meant for it (#1444).

        The closest words must score `floor` or more and have all but one of the wake word's letters, so
        "Harvest, ..." counts but room talk such as "How are you?" or "Have you eaten?" doesn't. The full
        wake word later on ("What's the time, ARVEX?") counts too. Pass `best` if `match()` already ran.
        """
        if best is None:
            best = self.match(transcript)
        if best.detected:
            return False
        if best.score >= floor and len(set(self.wake_word.replace(" ", "")) - set(best.heard)) <= 1:
            return True
        return any(max(fuzz.ratio(word, alias) for alias in self.aliases) >= self.threshold
                   for word in _WORD.findall(transcript.lower()))


def _remainder(transcript: str, words_consumed: int) -> str:
    """Return the original text after the first `words_consumed` words, tidied."""
    # Match on the original text: lower() can change string length (e.g. "İ").
    matches = list(_WORD.finditer(transcript))
    if words_consumed >= len(matches):
        return ""
    rest = transcript[matches[words_consumed].start():]
    return rest.strip(" ,.!?-").strip()
