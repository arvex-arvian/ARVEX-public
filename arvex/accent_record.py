# Accent check recording: read the lines aloud and save each one under `<data>/accent/`.
# Part of arvex/accent.py (#1728).

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import socket
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .accent_models import Clip
from .accent_score import FOLDER, LINES_SOURCE, RECORD_TIMEOUT
from .accent_suggest import _lines_in
from .audio import SAMPLE_RATE, Microphone, SegmenterConfig, SpeechSegmenter, check_mic, silent_mic_advice
from .config import Settings
from .voiceid import VoiceIdError, _write_atomic, load_wav

log = logging.getLogger("arvex.accent")


# ---------------------------------------------------------------- recording

def accent_folder(settings: Settings) -> Path:
    return settings.db_path.parent / FOLDER


def arvex_is_running(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def read_lines(folder: Path) -> list[str]:
    """The lines to read, copied from docs/accent-lines.txt the first time so they can be edited."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "lines.txt"
    if not target.exists():
        shutil.copyfile(LINES_SOURCE, target)
    return [line.strip() for line in _lines_in(target) if line.strip() and not line.strip().startswith("#")]


def save_clip(folder: Path, number: int, text: str, audio: np.ndarray, width: int = 2) -> None:
    """`NN.wav` and `NN.txt`; `width` 3 gives the reading set's `NNN` names (#1065)."""
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()

    def write_wav(handle) -> None:
        with wave.open(handle, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(pcm)

    folder.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(folder, 0o700)  # mostly a no-op on Windows, where the user profile's permissions protect it
    _write_atomic(folder / f"{number:0{width}d}.txt", lambda h: h.write(text.encode("utf-8")))
    _write_atomic(folder / f"{number:0{width}d}.wav", write_wav)


def load_clips(folder: Path) -> list[Clip]:
    clips = []
    for wav in sorted(folder.glob("[0-9][0-9].wav")):
        try:
            audio, rate = load_wav(wav)
            expected = wav.with_suffix(".txt").read_text(encoding="utf-8").strip()
        except (VoiceIdError, OSError, UnicodeDecodeError):
            log.warning("Skipping %s: it or its text can't be read.", wav.name)
            continue
        if rate == SAMPLE_RATE and expected:
            clips.append(Clip(int(wav.stem), expected, audio))
    return clips


async def _record_line(mic: Microphone, segmenter: SpeechSegmenter) -> np.ndarray | None:
    segmenter.reset()
    mic.drain()

    async def until_spoken() -> np.ndarray:
        while True:
            audio = segmenter.process(await mic.read())
            if audio is not None:
                return audio

    try:
        return await asyncio.wait_for(until_spoken(), RECORD_TIMEOUT)
    except asyncio.TimeoutError:
        return None


async def record(settings: Settings, ask: Callable[[str], str] = input, say: Callable[[str], None] = print,
                 running: Callable[[int], bool] = arvex_is_running) -> int:
    if running(settings.port):
        say("Close ARVEX first, it would act on these commands.")
        return 1
    folder = accent_folder(settings)
    lines = read_lines(folder)
    try:
        mic_check = await asyncio.to_thread(check_mic, settings.mic_device)
    except Exception as exc:  # no mic, or no audio library
        say(f"Couldn't use the microphone: {exc}")
        return 1
    if mic_check.silent:
        say(silent_mic_advice(mic_check, "Then run this command again."))
        return 1
    mic = Microphone(settings.mic_device)
    segmenter = SpeechSegmenter(SegmenterConfig(max_seconds=10))
    mic.start()
    saved = 0
    try:
        for number, text in enumerate(lines, start=1):
            while True:
                say(f"\nLine {number} of {len(lines)}:  {text}")
                answer = (await asyncio.to_thread(ask, "Press Enter, then read it. (s = skip, q = quit) ")).strip()
                if answer.lower() == "q":
                    say(f"Saved {saved} recordings in {folder}.")
                    return 0
                if answer.lower() == "s":
                    break
                say("Listening...")
                audio = await _record_line(mic, segmenter)
                if audio is None:
                    say("I didn't hear anything. Try again.")
                    continue
                save_clip(folder, number, text, audio)
                saved += 1
                say(f"Saved ({audio.size / SAMPLE_RATE:.1f} s).")
                if (await asyncio.to_thread(ask, "Enter = next line, r = record it again ")).strip().lower() != "r":
                    break
    finally:
        mic.stop()
    say(f"Done: {saved} recordings in {folder}. Now run: python -m arvex.accent check")
    return 0
