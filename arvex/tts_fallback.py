"""Edge first, the local voice when Edge fails, and the retry both voices share. Moved out of `tts.py` (#1730)."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from .tts_audio import Synthesizer, _short

if TYPE_CHECKING:
    from .tts import KokoroSynthesizer

log = logging.getLogger("arvex.tts")  # the name its lines had before the split


class FallbackSynthesizer:
    """Use Edge first; when it fails, speak with the local voice instead of going silent.

    A dropped connection is often a blip, so Edge is tried again up to `retries` times, `retry_wait`
    apart, before the local voice speaks (a timeout is not retried: it already took long enough).
    After `failures_to_switch` sentences in a row fail that way, stay on the local voice for
    `stay_seconds`, so every sentence doesn't wait on a service that is down, then try Edge again.
    """

    def __init__(self, primary: Synthesizer, backup: KokoroSynthesizer, primary_timeout: float = 8.0,
                 failures_to_switch: int = 2, stay_seconds: float = 60.0, retries: int = 2,
                 retry_wait: float = 0.3) -> None:
        self.primary = primary
        self.backup = backup
        self.primary_timeout = primary_timeout
        self.retries = retries
        self.retry_wait = retry_wait
        self.failures_to_switch = failures_to_switch
        self.stay_seconds = stay_seconds
        self._failures = 0
        self._local_until = 0.0

    @property
    def on_backup(self) -> bool:
        return time.monotonic() < self._local_until

    async def synthesize(self, text: str) -> bytes:
        if self.on_backup:
            try:
                return await self.backup.synthesize(text)
            except Exception:  # e.g. a damaged model file: Edge may be back by now
                log.warning("The backup voice failed; trying the online voice again.", exc_info=True)
                self._local_until = 0.0
                return await asyncio.wait_for(self.primary.synthesize(text), self.primary_timeout)
        try:
            audio = await self._primary_with_retries(text)
        except Exception as exc:
            if not self.backup.ready:
                raise
            self._failures += 1
            log.warning("The online voice dropped (%s); speaking this sentence with the backup voice.",
                        _short(exc))
            log.debug("Online voice failure", exc_info=True)
            if self._failures >= self.failures_to_switch:
                self._failures = 0
                self._local_until = time.monotonic() + self.stay_seconds
                log.warning("Using the backup voice for the next %.0f minutes.", self.stay_seconds / 60)
        else:
            self._failures = 0
            return audio
        return await self.backup.synthesize(text)

    async def _primary_with_retries(self, text: str) -> bytes:
        return await _with_retries(self.primary, text, self.primary_timeout, self.retries, self.retry_wait)


async def _with_retries(voice: Synthesizer, text: str, timeout: float, retries: int, retry_wait: float) -> bytes:
    """`voice.synthesize(text)`, tried again after an error (not after a timeout: that took long enough)."""
    for attempt in range(retries + 1):
        try:
            audio = await asyncio.wait_for(voice.synthesize(text), timeout)
        except asyncio.TimeoutError:
            raise
        except Exception as exc:
            if attempt == retries:
                raise
            log.info("The online voice blipped (%s); trying again.", _short(exc))
            await asyncio.sleep(retry_wait)
        else:
            return audio
    raise AssertionError("unreachable")  # pragma: no cover
