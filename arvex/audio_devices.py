# Microphone devices: listing them, measuring their level, and advice for a mic that hears nothing.
# Part of arvex/audio.py (#1728).

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from .audio_frames import SAMPLE_RATE

log = logging.getLogger("arvex.audio")


def _parse_device(device: str | int | None) -> str | int | None:
    if device is None or isinstance(device, int):
        return device
    return int(device) if device.strip().isdigit() else device


def list_input_devices() -> list[str]:
    import sounddevice as sd

    names = []
    for index, info in enumerate(sd.query_devices()):
        if info.get("max_input_channels", 0) > 0:
            names.append(f"{index}: {info['name']}")
    return names


SILENT_RMS = 0.0003  # a muted or unworn mic reads about 0.00001; even a quiet room reads 0.001 or more


@dataclass
class MicCheck:
    name: str
    level: float
    others: list[tuple[int, str]]  # (number, name) of other mics that do pick up sound

    @property
    def silent(self) -> bool:
        return self.level <= SILENT_RMS


def measure_level(device: str | int | None = None, seconds: float = 1.0) -> float:
    """Record `seconds` from a mic and return its RMS level."""
    import sounddevice as sd

    audio = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                   device=_parse_device(device))
    sd.wait()
    return float(np.sqrt(np.mean(audio * audio))) if audio.size else 0.0


def mics_that_hear(skip_name: str, seconds: float = 0.5) -> list[tuple[int, str]]:
    """Listen briefly to each other mic (on the default sound system) and return the ones that hear sound."""
    import sounddevice as sd

    try:
        hostapi = sd.query_devices(kind="input")["hostapi"]  # Windows lists each mic once per sound system
    except Exception:
        hostapi = None
    found = []
    for index, info in enumerate(sd.query_devices()):
        if info.get("max_input_channels", 0) <= 0 or info["name"] == skip_name:
            continue
        if hostapi is not None and info.get("hostapi") != hostapi:
            continue
        try:
            level = measure_level(index, seconds)
        except Exception as exc:
            log.debug("Couldn't listen to mic %d (%s): %s", index, info["name"], exc)
            continue
        if level > SILENT_RMS:
            found.append((index, info["name"]))
    return found


def check_mic(device: str | int | None = None, seconds: float = 1.0) -> MicCheck:
    """Measure the chosen mic; if it's silent, also find the other mics that do pick up sound."""
    import sounddevice as sd

    name = sd.query_devices(_parse_device(device), kind="input")["name"]
    level = measure_level(device, seconds)
    others = mics_that_hear(name) if level <= SILENT_RMS else []
    return MicCheck(name, level, others)


def silent_mic_advice(check: MicCheck, restart: str) -> str:
    """Beginner steps for a mic that hears nothing. `restart` says how to try again."""
    lines = [f'Your microphone "{check.name}" isn\'t picking up any sound. '
             "It may be muted, switched off, or a headset you're not wearing."]
    if check.others:
        lines.append("These microphones do pick up sound:")
        lines += [f"    {name}  ->  ARVEX_MIC_DEVICE={index}" for index, name in check.others]
        lines += [
            "To use one of them:",
            "  1. Open Command Prompt in the ARVEX folder, type  notepad .env  and press Enter.",
            "  2. Find the line that starts with ARVEX_MIC_DEVICE= (or add it at the end).",
            f"  3. Change it to the line shown above, for example  ARVEX_MIC_DEVICE={check.others[0][0]}",
            "  4. Press Ctrl+S to save, then close Notepad.",
            f"  5. {restart}",
        ]
    else:
        lines += [
            "No other microphone picked up sound either. To fix it:",
            "  1. Open Windows Settings, then System, then Sound.",
            "  2. Under Input, pick the microphone you use and check it isn't muted.",
            "  3. Speak and watch the volume bar move.",
            "  4. Also open Settings, then Privacy & security, then Microphone, and turn on",
            "     \"Let desktop apps access your microphone\".",
            f"  5. {restart}",
        ]
    return "\n".join(lines)
