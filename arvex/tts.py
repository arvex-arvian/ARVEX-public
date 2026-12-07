"""Text-to-speech: Microsoft Edge's free neural voices (default: Ryan, British male), with a local backup voice.

Split into small modules (#1730): Edge in `tts_edge.py`, the Edge-then-local fallback in `tts_fallback.py`, the
Sinhala voice in `tts_sinhala.py` and the shared WAV helpers in `tts_audio.py`. The local Kokoro voice stays
here. Every name that moved is imported back, so `from arvex.tts import X` keeps working.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import threading
import time  # noqa: F401  tests patch `tts.time.monotonic`
import urllib.request
from pathlib import Path

from .tts_audio import (  # noqa: F401
    Synthesizer,
    _short,
    estimate_audio_seconds,
    estimate_mp3_seconds,
    is_wav,
    to_wav,
)
from .tts_edge import EdgeSynthesizer  # noqa: F401
from .tts_fallback import FallbackSynthesizer, _with_retries  # noqa: F401
from .tts_sinhala import (  # noqa: F401
    QUIET_CLIP_SECONDS,
    SINHALA_VOICE,
    SINHALA_VOICE_DOWN,
    SINHALA_VOICE_OFF,
    WHICH_SINHALA_OFF,
    SinhalaVoice,
    _quiet_clip,
    which_sinhala,
)
from .voices import VoicePreset, blend_style, shape

log = logging.getLogger(__name__)


# Kokoro: a free voice that runs on this PC, so ARVEX can still talk when Edge's service is down.
KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin")  # about 90 MB and 27 MB
# The full-quality model (about 325 MB): clearer once the voice presets lower the pitch. Used when present.
KOKORO_HQ_FILE = "kokoro-v1.0.onnx"
# Checked after download, so a tampered or broken file is never loaded.
KOKORO_SHA256 = {
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
}
MAX_DOWNLOAD_BYTES = 400 * 1024 * 1024


def local_voice_ready(model_dir: Path) -> bool:
    return all((model_dir / name).is_file() for name in KOKORO_FILES)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def download_local_voice(model_dir: Path, progress=print, hashes: dict[str, str] = KOKORO_SHA256) -> None:
    """Download the local voice's files, skipping any that are already there and intact."""
    model_dir.mkdir(parents=True, exist_ok=True)
    for name in hashes:  # the two backup voice files, then the full-quality model
        target = model_dir / name
        if target.is_file() and _sha256(target) == hashes[name]:
            progress(f"{name} is already downloaded")
            continue
        progress(f"Downloading {name} ...")
        partial = target.with_name(name + ".part")  # renamed only when complete and checked
        size = 0
        try:
            with urllib.request.urlopen(KOKORO_RELEASE + name, timeout=60) as response, partial.open("wb") as out:
                while block := response.read(1 << 20):
                    size += len(block)
                    if size > MAX_DOWNLOAD_BYTES:
                        raise OSError(f"{name} is bigger than expected, so the download was stopped")
                    out.write(block)
            if _sha256(partial) != hashes[name]:
                raise OSError(f"{name} didn't download correctly (its checksum doesn't match)")
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
    progress(f"The backup voice is ready in {model_dir}")


def load_kokoro(model_dir: Path):
    """Kokoro from `model_dir`: the full model when it is downloaded, otherwise the small one."""
    from kokoro_onnx import Kokoro

    model = model_dir / KOKORO_HQ_FILE
    if not model.is_file():
        model = model_dir / KOKORO_FILES[0]
    return Kokoro(str(model), str(model_dir / KOKORO_FILES[1]))


class KokoroSynthesizer:
    """Speaks on this PC with Kokoro (no internet needed).

    With a `preset` (see `voices.py`) it speaks in that deep blended voice; without one it uses the
    plain Kokoro `voice` (British male: bm_george, bm_lewis).
    """

    def __init__(self, model_dir: Path, voice: str = "bm_george", speed: float = 1.0,
                 preset: VoicePreset | None = None) -> None:
        self.model_dir = model_dir
        self.voice = voice
        self.speed = speed
        self.preset = preset  # swapped by "change voice"; read once per sentence
        self._kokoro = None
        self._shape_warned = False
        # A thread lock, not an asyncio one: a cancelled sentence's thread keeps running, and the next
        # sentence must still wait for it (two at once would also load the model twice).
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return local_voice_ready(self.model_dir)

    def _load(self):
        if self._kokoro is None:
            self._kokoro = load_kokoro(self.model_dir)
        return self._kokoro

    def _speak(self, text: str) -> bytes:
        preset = self.preset
        with self._lock:  # one sentence at a time, so prefetching can't pile up CPU work
            kokoro = self._load()
            if preset is None:
                samples, rate = kokoro.create(text, voice=self.voice, speed=self.speed, lang="en-gb")
            else:
                samples, rate = kokoro.create(text, voice=blend_style(kokoro, preset), speed=preset.speed,
                                              lang=preset.lang)
        if preset is not None:
            try:
                samples = shape(samples, rate, preset)
            except OSError as exc:  # still speak, just without the deeper pitch
                if not self._shape_warned:
                    self._shape_warned = True
                    log.warning("Couldn't deepen the %s voice (%s); speaking it unchanged.", preset.name, exc)
        return to_wav(samples, rate)

    async def warm_up(self) -> None:
        """Load the model and speak one word, so the first real sentence isn't slow."""
        await self.synthesize("Ready.")

    async def synthesize(self, text: str) -> bytes:
        """Return WAV audio for `text`."""
        if not self.ready:
            raise RuntimeError("The backup voice isn't downloaded. Run:  .venv\\Scripts\\python -m arvex "
                               "--download-voice")
        return await asyncio.to_thread(self._speak, text)
