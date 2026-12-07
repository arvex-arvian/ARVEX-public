"""The Sinhala voice (#70): Edge's Sri Lankan voice, and the short English line when it can't speak.
Moved out of `tts.py` (#1730)."""

from __future__ import annotations

import logging
import re
import time

from .tts_audio import Synthesizer, _short, to_wav
from .tts_fallback import _with_retries

log = logging.getLogger("arvex.tts")  # the name its lines had before the split

SINHALA_VOICE = "si-LK-SameeraNeural"  # Edge's free Sri Lankan male voice
QUIET_CLIP_SECONDS = 0.2
SINHALA_VOICE_DOWN = "I can't reach my Sinhala voice right now, sir. It's on the screen instead."
SINHALA_VOICE_OFF = "My Sinhala voice is switched off, sir. It's on the screen instead."
WHICH_SINHALA_OFF = "My Sinhala voice is switched off, sir."


def which_sinhala(voice: str | None) -> str:
    """ARVEX's answer to "which voice do you use for Sinhala?": a spoken name, never the raw voice ID."""
    if not voice:
        return WHICH_SINHALA_OFF
    if voice == SINHALA_VOICE:
        return "For Sinhala I use Sameera, Microsoft's Sri Lankan male voice."
    name = re.sub(r"Neural$", "", re.sub(r"^[A-Za-z]{2,3}-[A-Za-z]{2}-", "", voice)) or voice
    return f"For Sinhala I use {name}."


class SinhalaVoice:
    """Speaks the sentences written in Sinhala script with Edge's Sinhala voice (#70).

    Kokoro and the clone can't speak Sinhala, so a Sinhala sentence never goes to them. When the Sinhala
    voice is off (`edge` is None) or Edge fails, `say_instead` (ARVEX's English voice) says one short line
    instead, and the next Sinhala sentences within `quiet_seconds` are a short silent clip, so the line is
    said once per reply. Nothing is raised for that: the assistant would take the voice as down and skip
    the English sentences too. The text is still on the face.
    """

    def __init__(self, edge: Synthesizer | None, say_instead: Synthesizer, down_line: str, off_line: str,
                 timeout: float = 5.0, retries: int = 1, retry_wait: float = 0.3,
                 quiet_seconds: float = 30.0) -> None:
        self.edge = edge
        self.say_instead = say_instead
        self.down_line = down_line
        self.off_line = off_line
        self.timeout = timeout
        self.retries = retries
        self.retry_wait = retry_wait
        self.quiet_seconds = quiet_seconds
        self._quiet_until = 0.0

    @property
    def voice(self) -> str | None:
        """The Edge voice name, or None when the Sinhala voice is off."""
        return getattr(self.edge, "voice", None) if self.edge is not None else None

    async def synthesize(self, text: str) -> bytes:
        if time.monotonic() < self._quiet_until:
            return _quiet_clip()
        if self.edge is None:
            return await self._say_instead(self.off_line)
        try:
            return await _with_retries(self.edge, text, self.timeout, self.retries, self.retry_wait)
        except Exception as exc:
            log.warning("The Sinhala voice failed (%s); saying so in English instead.", _short(exc))
            log.debug("Sinhala voice failure", exc_info=True)
        if time.monotonic() < self._quiet_until:  # another sentence said the line while this one waited
            return _quiet_clip()
        return await self._say_instead(self.down_line)

    async def _say_instead(self, line: str) -> bytes:
        self._quiet_until = time.monotonic() + self.quiet_seconds  # before the await: sentences run side by side
        try:
            return await self.say_instead.synthesize(line)
        except BaseException:
            self._quiet_until = 0.0  # the line wasn't said, so the next sentence may say it
            raise


def _quiet_clip() -> bytes:
    return to_wav([0.0] * int(24000 * QUIET_CLIP_SECONDS), 24000)
