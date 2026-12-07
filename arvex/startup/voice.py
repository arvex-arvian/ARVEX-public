"""The voices: the stock chain, Dilshan's clone, the Sinhala voice and the backup voice on this PC."""

from __future__ import annotations

import logging

from ..config import Settings
from ..tts import (
    SINHALA_VOICE_DOWN,
    SINHALA_VOICE_OFF,
    EdgeSynthesizer,
    FallbackSynthesizer,
    KokoroSynthesizer,
    SinhalaVoice,
)
from ..voiceclone import SAVED_FILE, CloneSynthesizer, VoiceSelector
from ..voiceclone_openvoice import CLONE_BASE_SECONDS, CLONE_TIMEOUT, SECONDS_PER_CHAR, OpenVoiceEngine
from ..voiceclone_openvoice import PACKAGE as CLONE_PACKAGE
from ..voices import preset_named

log = logging.getLogger("arvex")

DOWNLOAD_VOICE_HINT = "To get it, type  .venv\\Scripts\\python -m arvex --download-voice  and press Enter."


def outbound_synthesizer(settings: Settings):
    """The voice for anything sent to another person (calls, SMS, email).

    It is always the stock chain, never Dilshan's clone, whatever ARVEX_TTS_ENGINE says.
    Every future outbound path must take its voice from here.
    """
    return build_stock_synthesizer(settings)


def build_synthesizer(settings: Settings) -> VoiceSelector:
    """The stock voice chain, with Dilshan's cloned voice in front of it when ARVEX_TTS_ENGINE=clone."""
    stock = build_stock_synthesizer(settings)
    engine = OpenVoiceEngine(settings.voice_data_dir, settings.clone_model_dir, settings.local_voice_dir,
                             settings.clone_base_voice)
    clone = CloneSynthesizer(engine, stock, settings.voice_data_dir, package=CLONE_PACKAGE, timeout=CLONE_TIMEOUT,
                             base=CLONE_BASE_SECONDS, per_char=SECONDS_PER_CHAR)
    return VoiceSelector(stock, clone, settings.tts_engine, settings.voice_data_dir / SAVED_FILE,
                         local=local_voice_of(stock), sinhala=build_sinhala_voice(settings, stock))


def build_sinhala_voice(settings: Settings, say_instead) -> SinhalaVoice:
    """Edge's Sinhala voice for sentences in Sinhala script (#70). Off with ARVEX_SINHALA_VOICE=off or
    ARVEX_TTS=local (nothing is sent to Edge then); ARVEX says so in English instead."""
    edge = None
    if settings.sinhala_voice is not None and settings.tts != "local":
        edge = EdgeSynthesizer(settings.sinhala_voice)  # its own pitch: Ryan's -2Hz isn't for Sameera
    return SinhalaVoice(edge, say_instead, SINHALA_VOICE_DOWN, SINHALA_VOICE_OFF)


def build_stock_synthesizer(settings: Settings):
    """Edge's online voice, the local backup voice, or Edge with the backup behind it (ARVEX_TTS)."""
    edge = EdgeSynthesizer(settings.voice, settings.voice_rate, settings.voice_pitch)
    local = KokoroSynthesizer(settings.local_voice_dir, settings.local_voice,
                              preset=preset_named(settings.voice_preset))
    if settings.tts == "local":
        if not local.ready:  # e.g. an install that hasn't run --download-voice yet: talk via Edge meanwhile
            log.warning("The voice on this PC isn't downloaded, so ARVEX uses the online voice for now. %s",
                        DOWNLOAD_VOICE_HINT)
            return edge
        return local
    if settings.tts == "auto" and local.ready:
        return FallbackSynthesizer(edge, local)
    return edge


def local_voice_of(synthesizer) -> KokoroSynthesizer | None:
    if isinstance(synthesizer, VoiceSelector):
        synthesizer = synthesizer.stock
    if isinstance(synthesizer, KokoroSynthesizer):
        return synthesizer
    return getattr(synthesizer, "backup", None)


async def warm_up_local_voice(voice: KokoroSynthesizer) -> None:
    try:
        await voice.warm_up()
        log.info("The backup voice on this PC is loaded.")
    except Exception as exc:
        log.warning("The backup voice didn't load (%s). ARVEX will show text if the online voice fails.", exc)
