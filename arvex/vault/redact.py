"""One redactor for every place ARVEX writes, sends or shows text (design: docs/design/act-as-me.md, #371).

The vault backends push their values in (``learn``) while unlocked and ``lock()`` clears them. No method
returns a value, so the redactor is a write-only sink: callers never hold a secret they didn't have already.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from ..stt import Transcript
from .types import SecretStr

MASK = "[secret]"
MIN_LENGTH = 4  # shorter values would redact ordinary words


def _squash(text: str) -> str:
    """Casefolded letters and digits only, so "Hunter 2" matches ``hunter2`` (undoes Whisper's spacing)."""
    return "".join(c for c in text.casefold() if c.isalnum())


class Redactor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: set[str] = set()
        self._squashed: set[str] = set()
        self._pattern: re.Pattern[str] | None = None
        self._squashed_pattern: re.Pattern[str] | None = None

    def __repr__(self) -> str:
        return f"Redactor({len(self._values)} values)"

    def learn(self, value: SecretStr | str) -> None:
        text = value.get_secret_value() if isinstance(value, SecretStr) else value
        if len(text) < MIN_LENGTH:
            return
        with self._lock:
            self._values.add(text)
            squashed = _squash(text)
            if len(squashed) >= MIN_LENGTH:
                self._squashed.add(squashed)
            self._rebuild()

    def clear(self) -> None:
        with self._lock:
            self._values = set()
            self._squashed = set()
            self._rebuild()

    def _rebuild(self) -> None:
        def join(items: set[str]) -> re.Pattern[str] | None:
            if not items:
                return None
            return re.compile("|".join(re.escape(v) for v in sorted(items, key=len, reverse=True)))

        self._pattern = join(self._values)
        self._squashed_pattern = join(self._squashed)

    def scrub(self, text: str) -> str:
        pattern = self._pattern
        if pattern is None or not text:
            return text
        return pattern.sub(MASK, text)

    def scrub_obj(self, obj: Any) -> Any:
        """A copy of dicts, lists and tuples with every string scrubbed. Untouched when nothing is learned."""
        if self._pattern is None:
            return obj
        return self._walk(obj)

    def _walk(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.scrub(obj)
        if isinstance(obj, dict):
            return {(self.scrub(k) if isinstance(k, str) else k): self._walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._walk(v) for v in obj]
        if isinstance(obj, tuple):
            return tuple(self._walk(v) for v in obj)
        return obj

    def found(self, text: str) -> bool:
        """True if a saved value is in ``text``, exactly or with spaces and punctuation changed."""
        pattern, squashed = self._pattern, self._squashed_pattern
        if pattern is None:
            return False
        if pattern.search(text):
            return True
        return squashed is not None and squashed.search(_squash(text)) is not None


REDACTOR = Redactor()


class RedactingFormatter(logging.Formatter):
    """Wraps a handler's formatter: the finished text, traceback included, is scrubbed."""

    def __init__(self, inner: logging.Formatter, redactor: Redactor | None = None) -> None:
        super().__init__()
        self._inner = inner
        self._redactor = redactor or REDACTOR

    def format(self, record: logging.LogRecord) -> str:
        return self._redactor.scrub(self._inner.format(record))


class RedactingTranscriber:
    """Wraps a transcriber: speech holding a saved value becomes ``[secret]`` (the whole utterance) at once."""

    def __init__(self, inner: Any, redactor: Redactor | None = None) -> None:
        self._inner = inner
        self._redactor = redactor or REDACTOR

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def transcribe_scored(self, audio: Any, hint: str = "") -> Any:
        args = (audio, hint) if hint else (audio,)
        scorer = getattr(self._inner, "transcribe_scored", None)
        if scorer is None:  # a transcriber that doesn't score
            return Transcript(await self.transcribe(*args), None)
        scored = await scorer(*args)
        if self._redactor.found(scored.text):
            return type(scored)(MASK, None)
        return scored

    async def transcribe(self, audio: Any, hint: str = "") -> str:
        args = (audio, hint) if hint else (audio,)
        text = await self._inner.transcribe(*args)
        return MASK if self._redactor.found(text) else text
