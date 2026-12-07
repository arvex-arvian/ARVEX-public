"""The voices a Short's voiceover can use (#843, #1108): the stock Edge voice line by line, the dialogue voice
check, and finding ARVEX's own voice. Split out of `voiceover.py` (#1767).
`from arvex.youtube.voiceover import X` still works for every name here."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Protocol

from .voiceover_audio import VoiceoverFailed, _Clip

log = logging.getLogger("arvex.youtube.voiceover")  # the same logger name as before the split

EDGE_LINE_TIMEOUT = 30.0
DEFAULT_VOICE = "en-GB-RyanNeural"  # the stock Edge voice


class Synthesizer(Protocol):
    async def synthesize(self, text: str) -> bytes: ...


async def _speak_edge_line(edge: Synthesizer, text: str, n: int) -> _Clip:
    with_words = getattr(edge, "synthesize_with_words", None)
    try:
        if with_words is not None:
            audio, boundaries = await asyncio.wait_for(with_words(text), EDGE_LINE_TIMEOUT)
        else:
            audio, boundaries = await asyncio.wait_for(edge.synthesize(text), EDGE_LINE_TIMEOUT), None
    except Exception as exc:  # never the text in the log
        log.warning("Short voiceover: the Edge voice failed on line %d (%s)", n, type(exc).__name__)
        raise VoiceoverFailed("the voice service didn't answer") from None
    if not audio:
        raise VoiceoverFailed("the voice service sent no audio")
    return _Clip(text, audio, list(boundaries) if boundaries else None)


async def _speak_edge(edge: Synthesizer, lines: list[str]) -> list[_Clip]:
    return [await _speak_edge_line(edge, text, n) for n, text in enumerate(lines, 1)]


def _check_voices(speakers: list[str], voices: Mapping[str, Synthesizer]) -> None:
    """Two different stock voices, one per speaker, and never ARVEX's own: VoiceoverFailed before any call."""
    if len(set(speakers)) != 2 or any(s not in voices for s in speakers):
        raise VoiceoverFailed("a dialogue needs two speakers, each with a voice")
    ids = {s: getattr(voices[s], "voice", None) for s in set(speakers)}
    if len(set(ids.values())) != 2 or any(not isinstance(i, str) or not i for i in ids.values()):
        raise VoiceoverFailed("the two speakers need two different voices")
    if DEFAULT_VOICE in ids.values():
        raise VoiceoverFailed("a dialogue never uses ARVEX's own voice")


def _ready(own: Synthesizer | None) -> bool:
    return own is not None and getattr(own, "ready", True)


def edge_voice(voice: str = DEFAULT_VOICE) -> Synthesizer:
    """The stock Edge voice (free, online)."""
    from ..tts import EdgeSynthesizer

    return EdgeSynthesizer(voice)


def own_voice_of(synthesizer) -> Synthesizer | None:
    """ARVEX's Kokoro voice inside the live voice chain, or None. Never the clone (same rule as
    `main.local_voice_of`)."""
    from ..tts import KokoroSynthesizer

    stock = getattr(synthesizer, "stock", synthesizer)  # a VoiceSelector holds the stock chain
    if isinstance(stock, KokoroSynthesizer):
        return stock
    backup = getattr(stock, "backup", None)
    return backup if isinstance(backup, KokoroSynthesizer) else None
