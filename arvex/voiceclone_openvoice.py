"""Dilshan's own voice with OpenVoice v2 (local, MIT). Off by default and never imported in CI.

Kokoro speaks each sentence in a base voice, then OpenVoice's tone colour converter gives it the
timbre of Dilshan's recording. Spike #128 measured this at about real time on the PC's CPU (Kokoro
1.0-1.8 s plus 1.4-2.8 s to convert one sentence); bm_lewis was the closest base voice. It only
ever reads Dilshan's recording from inside `data/voice/`, and nothing leaves the PC.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from pathlib import Path

from .tts import load_kokoro, to_wav
from .voiceclone import find_recording
from .voices import TARGET_PEAK

PACKAGE = "openvoice"
OPENVOICE_COMMIT = "74a1d147b17a8c3092dd5430504bd83ef6c7eb23"  # the version tested on the PC (#128)
DEFAULT_BASE_VOICE = "bm_lewis"
CLONE_TIMEOUT = 10.0  # the most any sentence may take, however long
# A sentence may take about as long as it takes to say (speech is about 15 characters a second), so a
# reply never stalls on Dilshan's voice: the normal voice speaks a sentence that runs over (#832).
CLONE_BASE_SECONDS = 1.5
SECONDS_PER_CHAR = 0.07
TAU = 0.3
# About 25 s of the base voice, so its own timbre can be measured and swapped for Dilshan's.
BASE_SCRIPT = (
    "Good evening. All systems are online and running well. I have checked your calendar, and your "
    "first meeting is at nine tomorrow morning. The weather today is clear, with a light breeze from "
    "the south. I finished the update a few minutes ago, and everything is working as it should. "
    "Would you like me to read out your messages, or shall I keep quiet for a while?"
)


def converter_files(model_dir: Path) -> tuple[Path, Path]:
    """config.json and checkpoint.pth of the converter: in `converter/` (as Hugging Face ships them) or loose."""
    folder = model_dir / "converter"
    if not (folder / "config.json").is_file():
        folder = model_dir
    return folder / "config.json", folder / "checkpoint.pth"


def make_converter(config: Path):
    """OpenVoice's ToneColorConverter on the CPU, without its audio watermark.

    At the pinned commit, `ToneColorConverter(..., enable_watermark=False)` passes the keyword on to a base
    class that rejects it, and leaving it out downloads and loads the wavmark model. So this does what its
    `__init__` does, minus the watermark.
    """
    # Heavy, so imported only here and installed by scripts\setup-own-voice.bat, not requirements.txt.
    from openvoice.api import OpenVoiceBaseClass, ToneColorConverter

    converter = ToneColorConverter.__new__(ToneColorConverter)
    OpenVoiceBaseClass.__init__(converter, str(config), device="cpu")
    converter.watermark_model = None
    converter.version = getattr(converter.hps, "_version_", "v1")
    return converter


class OpenVoiceEngine:
    def __init__(self, voice_dir: Path, model_dir: Path | None = None, kokoro_dir: Path | None = None,
                 base_voice: str = DEFAULT_BASE_VOICE, tau: float = TAU) -> None:
        self.voice_dir = voice_dir.resolve()
        self.model_dir = model_dir
        self.kokoro_dir = kokoro_dir
        self.base_voice = base_voice
        self.tau = tau
        self._kokoro = None
        self._converter = None
        self._source = None  # the base voice's timbre
        self._target = None  # Dilshan's timbre

    def reference(self) -> Path:
        """The recording to clone, refusing anything outside the voice folder."""
        found = find_recording(self.voice_dir)
        if found is None:
            raise FileNotFoundError("There is no recording of your voice in the voice folder")
        path = found.resolve()
        if not path.is_relative_to(self.voice_dir):
            raise PermissionError("The recording must be inside the voice folder")
        return path

    def needs(self) -> tuple[Path, ...]:
        """The model files that must be on disk before the clone can be switched on."""
        if self.model_dir is None or self.kokoro_dir is None:
            return ()
        return converter_files(self.model_dir)

    # Not thread-safe on its own: CloneSynthesizer calls load and render under its lock.
    def load(self) -> None:
        recording = self.reference()
        if self.model_dir is None or self.kokoro_dir is None:
            raise FileNotFoundError("The OpenVoice and Kokoro model folders aren't set")
        config, checkpoint = converter_files(self.model_dir)
        for path in (config, checkpoint):
            if not path.is_file():
                raise FileNotFoundError(f"The voice converter file {path.name} isn't downloaded")
        kokoro = load_kokoro(self.kokoro_dir)
        converter = make_converter(config)
        converter.load_ckpt(str(checkpoint))
        target = converter.extract_se([str(recording)])
        samples, rate = kokoro.create(BASE_SCRIPT, voice=self.base_voice, speed=1.0, lang="en-gb")
        source = converter.extract_se([io.BytesIO(to_wav(samples, rate))])
        self._kokoro, self._converter, self._source, self._target = kokoro, converter, source, target

    def render(self, text: str) -> tuple[Sequence[float], int]:
        import numpy as np

        if self._converter is None:
            raise RuntimeError("The OpenVoice engine isn't loaded")
        samples, rate = self._kokoro.create(text, voice=self.base_voice, speed=1.0, lang="en-gb")
        if len(samples) == 0:
            return [], rate
        audio = self._converter.convert(io.BytesIO(to_wav(samples, rate)), self._source, self._target,
                                        tau=self.tau)
        rate = self._converter.hps.data.sampling_rate
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        return (audio * (TARGET_PEAK / peak) if peak > TARGET_PEAK else audio), rate
