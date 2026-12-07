"""Voice lock and the speaker gate: who ARVEX listens to (wake gating, so kept small and alone)."""

from __future__ import annotations

import importlib.util

from ..config import Settings
from ..media import NoMedia, make_probe
from ..ownvoice import OwnVoiceConfig, OwnVoiceFilter
from ..speakergate import ANYONE, ENROLLED, GateConfig, SpeakerGate
from ..voiceid import EMBEDDING_FILE, PROFILE, EcapaVerifier

VOICE_LOCK_THREADS = 2  # CPU threads torch may use for voice lock, so speech to text keeps the rest


def build_verifier(settings: Settings, use_mic: bool) -> EcapaVerifier | None:
    """One voiceprint model shared by the own-voice filter and the speaker gate; None without torch and speechbrain."""
    have_models = all(importlib.util.find_spec(name) is not None for name in ("torch", "speechbrain"))
    return EcapaVerifier(settings.voice_dir / "model") if use_mic and have_models else None


def build_own_voice(settings: Settings, verifier: EcapaVerifier | None) -> OwnVoiceFilter:
    """The own-voice filter; its voiceprint check needs the verifier and is left out without it."""
    config = OwnVoiceConfig(window_seconds=settings.echo_window_seconds,
                            arvex_threshold=settings.self_voice_threshold)
    if verifier is None:
        return OwnVoiceFilter(config)
    return OwnVoiceFilter(config, verifier, settings.voice_dir)


def build_speaker_gate(settings: Settings, verifier: EcapaVerifier | None, own_voice: OwnVoiceFilter) -> SpeakerGate:
    """Only listen to enrolled voices (#253). Unset ARVEX_LISTEN_TO means enrolled once a dilshan voiceprint exists."""
    mode = settings.listen_to
    if not mode:
        enrolled = (settings.voice_dir / PROFILE / EMBEDDING_FILE).exists()
        mode = ENROLLED if enrolled else ANYONE
    config = GateConfig(mode, settings.voice_match_threshold, settings.voice_match_threshold_media)
    media = NoMedia()
    if verifier is not None:  # also for "only listen to me" said later
        media = make_probe(lambda: own_voice.in_window(own_voice.now(), own_voice.now()))
    return SpeakerGate(config, verifier, settings.voice_dir if verifier is not None else None, media)
