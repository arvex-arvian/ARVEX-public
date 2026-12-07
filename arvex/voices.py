"""ARVEX's own voices: deep Kokoro presets that run on this PC, picked by Dilshan from samples (#514).

Each preset blends Kokoro voice styles, then lowers the pitch (and, for some, lifts the clarity)
with ffmpeg's rubberband filter. The ffmpeg binary comes from the `imageio-ffmpeg` package, so
nothing needs installing by hand, and no audio ever leaves the PC.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

log = logging.getLogger(__name__)

SHAPE_TIMEOUT = 10.0  # seconds ffmpeg may take on one sentence
# Less mud at 250 Hz, more presence at 3.2 kHz, gentle compression: the deep voice stays easy to follow.
CLARITY = ("highpass=f=70,equalizer=f=250:width_type=o:width=1.2:g=-3,"
           "equalizer=f=3200:width_type=o:width=1.5:g=4,acompressor=threshold=0.1:ratio=2.5:attack=10:release=150")
TARGET_PEAK = 0.9


@dataclass(frozen=True)
class VoicePreset:
    key: str
    name: str  # what ARVEX calls it out loud: "the Deep voice"
    sample: str  # the sample file Dilshan picked it from
    blend: tuple[tuple[str, float], ...]  # Kokoro voice styles and their weights
    speed: float
    pitch: float  # pitch ratio for rubberband; 1.0 leaves it alone
    formant: str = "preserved"
    clear: bool = False
    lang: str = "en-us"
    words: tuple[str, ...] = ()  # other words Dilshan may say for it, including its number


# Pitch ratios take each blend's median pitch (with the full Kokoro model) to about 70 Hz.
PRESETS: tuple[VoicePreset, ...] = (
    VoicePreset("deep", "Deep", "01-deep-onyx-american", (("am_onyx", 1.0),), 0.92, 0.83,
                words=("onyx", "one", "1", "first")),
    VoicePreset("michael", "Michael", "04-deep-michael-american", (("am_michael", 1.0),), 0.92, 0.59,
                words=("two", "2", "second")),
    VoicePreset("clear", "Clear", "22-onyx-clear-deep", (("am_onyx", 1.0),), 0.95, 0.85, clear=True,
                words=("clearer", "three", "3", "third")),
    VoicePreset("duo", "Duo", "24-onyx-lewis-clear-deep", (("am_onyx", 1.0), ("bm_lewis", 1.0)), 0.95, 0.79,
                clear=True, words=("mix", "mixed", "lewis", "four", "4", "fourth")),
    VoicePreset("heavy", "Heavy", "26-onyx-heavy-mix-clear", (("am_onyx", 0.7), ("am_fenrir", 0.3)), 0.95, 0.74,
                clear=True, words=("heavier", "five", "5", "fifth")),
)
DEFAULT_PRESET = "deep"


def preset_named(key: str | None) -> VoicePreset | None:
    for preset in PRESETS:
        if preset.key == key:
            return preset
    return None


def next_preset(current: VoicePreset | None) -> VoicePreset:
    """The preset after `current`, wrapping round; the first one when nothing is set."""
    if current is None or current not in PRESETS:
        return PRESETS[0]
    return PRESETS[(PRESETS.index(current) + 1) % len(PRESETS)]


def audio_filter(preset: VoicePreset) -> str | None:
    """The ffmpeg filter chain for `preset`, or None when the raw Kokoro audio is used as it is."""
    parts = []
    if preset.pitch != 1.0:
        parts.append(f"rubberband=pitch={preset.pitch:.3f}:formant={preset.formant}:pitchq=quality:transients=crisp")
    if preset.clear:
        parts.append(CLARITY)
    return ",".join(parts) or None


def ffmpeg_path() -> str | None:
    """The ffmpeg that ships with imageio-ffmpeg. Never a PATH search, which on Windows also looks in the
    current folder."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError):
        return None


def shape(samples: Sequence[float], rate: int, preset: VoicePreset, ffmpeg: str | None = None,
          timeout: float = SHAPE_TIMEOUT):
    """Run `samples` through the preset's filter chain. Raises OSError when ffmpeg is missing or fails."""
    import numpy as np

    chain = audio_filter(preset)
    audio = np.asarray(samples, dtype=np.float32)
    if chain is None or audio.size == 0:
        return audio
    exe = ffmpeg or ffmpeg_path()
    if exe is None:
        raise OSError("ffmpeg isn't installed (pip install imageio-ffmpeg)")
    fmt = ["-f", "f32le", "-ac", "1", "-ar", str(rate)]
    try:
        done = subprocess.run([exe, "-hide_banner", "-loglevel", "error", *fmt, "-i", "pipe:0", "-af", chain,
                               *fmt, "pipe:1"], input=audio.tobytes(), capture_output=True, timeout=timeout,
                              check=False)
    except subprocess.TimeoutExpired as exc:
        raise OSError("ffmpeg took too long shaping the voice") from exc
    if done.returncode != 0 or not done.stdout:
        raise OSError(f"ffmpeg couldn't shape the voice (exit code {done.returncode})")
    shaped = np.frombuffer(done.stdout, dtype=np.float32)
    peak = float(np.max(np.abs(shaped))) if shaped.size else 0.0
    return shaped * (TARGET_PEAK / peak) if peak > TARGET_PEAK else shaped


def blend_style(kokoro, preset: VoicePreset):
    """The weighted mean of the preset's Kokoro voice styles."""
    import numpy as np

    styles = [kokoro.get_voice_style(name) * weight for name, weight in preset.blend]
    return np.sum(styles, axis=0) / sum(weight for _, weight in preset.blend)
