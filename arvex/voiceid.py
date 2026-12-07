"""Voiceprint enrolment: build, replace and delete Dilshan's voiceprint from a WAV file.

Everything stays on this PC. The recording and the embedding are never logged, never sent to Claude and
never leave `<voice_dir>/<profile>/`. See docs/design/voice-id.md.

Split by #1729: constants, errors and audio checks in `voiceid_audio.py`, the voice lock in `voiceid_lock.py`.
Every name that moved is imported back here, so `from arvex.voiceid import X` keeps working.
"""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
import threading
import wave
from pathlib import Path

import numpy as np

from .voiceid_audio import (  # noqa: F401
    _PROFILE_NAME,
    EMBEDDING_FILE,
    FRAME_SECONDS,
    LOCK_MIN_SECONDS,
    LOCK_THRESHOLD,
    LOCK_WAIT_SECONDS,
    MAX_UPLOAD_SECONDS,
    MIN_SECONDS,
    MODEL_FILE,
    NEEDS_PACKAGES,
    PROFILE,
    RECORDING_FILE,
    SAMPLE_RATE,
    SILENCE_RMS,
    EnrolResult,
    QualityConfig,
    SpeakerVerifier,
    VoiceIdError,
    _frame_rms,
    _profile_dir,
    _resample,
    _speech_seconds,
    audio_from_wav,
    check_clip,
    estimate_noise_floor,
    load_wav,
    speech_seconds,
    strength,
)
from .voiceid_lock import (  # noqa: F401
    NOT_PEOPLE,
    ROLE_FILE,
    SpeakerCheck,
    SpeakerResult,
    SpeakerVerdict,
    Trigger,
    VoiceLockVerifier,
    _unknown,
    role_of,
)

log = logging.getLogger(__name__)


class EcapaVerifier:
    """SpeechBrain ECAPA-TDNN. torch and speechbrain are imported only when the model is first used."""

    MODEL = "speechbrain/spkrec-ecapa-voxceleb"

    def __init__(self, model_dir: Path, offline: bool = False, threads: int = 0) -> None:
        """`offline`: load only from `model_dir`, never fetch (voice lock). `threads`: cap torch's CPU threads."""
        self._model_dir = model_dir
        self._offline = offline
        self._threads = threads
        self._model = None
        self._lock = threading.Lock()  # enrolment, the own-voice check and the speaker gate share one model

    def _load(self):
        try:
            from speechbrain.inference.speaker import EncoderClassifier
        except ImportError as exc:
            raise VoiceIdError(NEEDS_PACKAGES) from exc
        if self._threads > 0:
            import torch

            torch.set_num_threads(self._threads)  # leave the CPU to speech to text
        if self._offline:
            if not (Path(self._model_dir) / MODEL_FILE).is_file():
                raise VoiceIdError("The voice model isn't downloaded yet.")
            return EncoderClassifier.from_hparams(source=str(self._model_dir), savedir=str(self._model_dir))
        return EncoderClassifier.from_hparams(source=self.MODEL, savedir=str(self._model_dir))

    def embed(self, audio: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
        with self._lock:
            if self._model is None:
                self._model = self._load()
            import torch

            with torch.no_grad():
                out = self._model.encode_batch(torch.from_numpy(np.asarray(audio, dtype=np.float32))[None, :])
            return out.squeeze().cpu().numpy()


def _write_atomic(target: Path, write) -> None:
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")  # mkstemp files are already user-only
    try:
        with os.fdopen(fd, "wb") as handle:
            write(handle)
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def enrol_voice(wav: Path, voice_dir: Path, verifier: SpeakerVerifier, profile: str = PROFILE) -> EnrolResult:
    """Compute the voiceprint from `wav` and store it, replacing an earlier one. Nothing is written on failure."""
    audio, sr = load_wav(wav)
    return enrol_audio(_resample(audio, sr), voice_dir, verifier, profile)


def _unit_embedding(verifier: SpeakerVerifier, audio: np.ndarray, failed: VoiceIdError) -> np.ndarray:
    try:
        vector = np.asarray(verifier.embed(audio, SAMPLE_RATE), dtype=np.float32).reshape(-1)
    except VoiceIdError:
        raise
    except Exception as exc:
        raise failed from exc
    norm = float(np.linalg.norm(vector))
    if vector.size == 0 or not np.isfinite(norm) or norm == 0.0:
        raise failed
    return vector / norm


def score_voice(audio: np.ndarray, voice_dir: Path, verifier: SpeakerVerifier, profile: str = PROFILE) -> float:
    """Cosine of `audio`'s voice against the saved voiceprint. Blocking (runs the model). Never logged or shown."""
    folder = _profile_dir(voice_dir, profile)
    try:
        saved = np.load(folder / EMBEDDING_FILE).astype(np.float32).reshape(-1)
    except (OSError, ValueError) as exc:
        raise VoiceIdError("There's no voiceprint to check against yet.") from exc
    heard = _unit_embedding(verifier, np.asarray(audio, dtype=np.float32),
                            VoiceIdError("I couldn't check your voice just now."))
    norm = float(np.linalg.norm(saved))
    if saved.size != heard.size or not np.isfinite(norm) or norm == 0.0:
        raise VoiceIdError("The saved voiceprint doesn't match this model. Enrol again.")
    return float(heard @ (saved / norm))


def enrol_audio(audio: np.ndarray, voice_dir: Path, verifier: SpeakerVerifier, profile: str = PROFILE) -> EnrolResult:
    """Like `enrol_voice` for 16 kHz mono audio already in memory. Nothing is written on failure."""
    folder = _profile_dir(voice_dir, profile)
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    speech = _speech_seconds(audio, SAMPLE_RATE)
    if speech == 0.0:
        raise VoiceIdError("That clip is silent. Check your microphone and record again.")
    if speech < MIN_SECONDS:
        raise VoiceIdError(f"Your clip has {speech:.1f} s of speech; I need at least {MIN_SECONDS:g} s. "
                           "Please record a longer one.")
    vector = _unit_embedding(verifier, audio, VoiceIdError("I couldn't compute the voiceprint. Nothing was saved."))

    replaced = (folder / EMBEDDING_FILE).exists()
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()

    def write_wav(handle) -> None:
        with wave.open(handle, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(pcm)

    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)  # on Windows this is mostly a no-op; the user profile ACL is what protects it
        _write_atomic(folder / RECORDING_FILE, write_wav)
        _write_atomic(folder / EMBEDDING_FILE, lambda handle: np.save(handle, vector))  # last, so it wins
    except OSError as exc:
        raise VoiceIdError("I couldn't save the voiceprint. Check that the folder can be written to.") from exc
    return EnrolResult(replaced=replaced, seconds=audio.size / SAMPLE_RATE)


def delete_voice(voice_dir: Path, profile: str = PROFILE) -> bool:
    """Remove the voiceprint and the stored recording. False means nothing was enrolled."""
    folder = _profile_dir(voice_dir, profile)
    if not folder.is_dir():
        return False
    try:
        for name in (EMBEDDING_FILE, RECORDING_FILE, ROLE_FILE):
            (folder / name).unlink(missing_ok=True)
        for leftover in folder.glob(".tmp-*"):
            leftover.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            folder.rmdir()
    except OSError as exc:
        raise VoiceIdError("I couldn't delete the voiceprint. Close anything using it and try again.") from exc
    return True
