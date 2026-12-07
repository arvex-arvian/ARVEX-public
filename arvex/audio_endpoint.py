"""Quick listening (#1980): end a listen turn once the words stop changing, not only on silence.

In a noisy room (a fan, hum, game noise) the level never drops far enough for the pause rule, but cheap partial
transcripts of the last few seconds stop changing as soon as the user stops talking. `StableText` is the rule
alone, pure and clocked by audio time, so tests drive it with fake times. The assistant's `partials.py` runs the
partial decodes and feeds their results in here.

Partial text is only compared, never kept past one turn, logged, stored or sent anywhere.
"""

from __future__ import annotations

import re

# The design's "every 0.4 s, unchanged for 0.8 s", on the 30 ms frame grid: 13 frames between partial starts, and
# a hold of exactly two of those gaps. With 0.4/0.8 the gaps round up to 14 frames (0.42 s) and the worst case
# after the last word is 0.42 + 0.84 = 1.26 s; with these it is 0.39 + 0.78 = 1.17 s, inside the 1.2 s target.
PARTIAL_EVERY = 0.39  # s of audio between partial starts (and only when none is running)
PARTIAL_WINDOW = 3.0  # s: each partial decodes the last part of the utterance so far
PARTIAL_MIN_SPEECH = 0.5  # s of speech before the first partial
PARTIAL_MAX_SILENCE = 0.3  # s of trailing silence after which no partial starts: the pause rule is about to end it
STABLE_SECONDS = 0.78  # unchanged this long (audio time): longer than a 0.6 s pause to think mid-sentence
MIN_REPEATS = 2  # partials in a row with the same words
TAIL_WORDS = 3  # only the last words are compared: a sliding window drops words off the front
MIN_PARTIAL_CONFIDENCE = 0.4  # below this a partial is likely noise ("Thank you." from a fan), so it doesn't count
SLOW_PARTIAL_SECONDS = 0.6  # a partial this slow ...
SLOW_PARTIALS_TO_STOP = 2  # ... this many times in a row stops partials for the rest of the turn


def tail_words(text: str, count: int = TAIL_WORDS) -> tuple[str, ...]:
    """The last `count` words, lowercased with punctuation removed: Whisper flips "." and "?" between runs."""
    words = re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split()
    return tuple(words[-count:])


class StableText:
    """Whether the partial transcripts have stopped changing. Fed in order, one partial at a time."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._tail: tuple[str, ...] = ()
        self._since = 0.0  # audio time of the first partial that had this tail
        self._repeats = 0

    def note(self, text: str, confidence: float | None, audio_end: float) -> bool:
        """Add one partial of the audio up to `audio_end` (s, audio clock). True means end the turn now.

        A partial that is empty or unsure (the decoder already drops one that only repeats the vocabulary
        prompt) starts the count again, so noise can never end a turn on its own.
        """
        tail = tail_words(text)
        if not tail or (confidence is not None and confidence < MIN_PARTIAL_CONFIDENCE):
            self.reset()
            return False
        if tail != self._tail:
            self._tail, self._since, self._repeats = tail, audio_end, 1
            return False
        self._repeats += 1
        return self._repeats >= MIN_REPEATS and audio_end - self._since >= STABLE_SECONDS - 1e-6
